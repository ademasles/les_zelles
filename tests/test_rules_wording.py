"""Wording variants: the matcher and the rules on synthetic CCTP sentences."""

from __future__ import annotations

import pytest

from zeal.domain.spec import Citation, Requirement, SpecField
from zeal.evaluation.harness import Expected, _comparable, matches
from zeal.extraction.rules import extract_with_rules
from zeal.ingest.chunking import chunk_document
from zeal.ingest.parsers import parse_document

F = SpecField


@pytest.mark.parametrize(
    ("want", "have"),
    [
        ("20.501", "conforme à la norme NF P 20-501"),
        ("20.501", "essais selon NF.P 20 501"),
        ("NF P 20-501", "essais selon NF.P 20.501"),
        ("DTU 39", "mise en oeuvre suivant le D.T.U. n°39"),
        ("DTU 39", "suivant le D.T.U. N° 39 Vitrerie"),
        ("1 aout 2006", "arrêté du 1er août 2006 relatif à l'accessibilité"),
        ("S.N.J.F", "joints titulaires du label S.N.J.F."),
        ("CERFF", "certificat d'essais CER.F.F"),
        ("NFS 61-937", "conforme aux normes NFS 61.937"),
        ("1.30 m", "commandes situées entre 0,90 et 1,30 m"),
        ("37 dB", "entrées d'air 37dB(A)"),
        ("thermolaqués", "profilés aluminium thermolaqué"),
        ("bande d'étanchéité", "pose d\u2019une bande d\u2019étanchéité à l\u2019air"),
        ("ferme-porte type « XR 40 »", 'ferme-porte type "XR 40"'),
        ("ferme-porte type \u201cXR 40\u201d", "ferme-porte type XR 40 à bras"),
    ],
)
def test_comparable_folds_wording_variants(want: str, have: str) -> None:
    assert _comparable(want) in _comparable(have)


@pytest.mark.parametrize(
    ("want", "have"),
    [
        ("20.501", "norme NF P 20.502"),
        ("DTU 39", "DTU 36.5"),
        ("4/16/4", "4/20/4"),
    ],
)
def test_comparable_keeps_different_values_apart(want: str, have: str) -> None:
    assert _comparable(want) not in _comparable(have)


def _extract(body: str, heading: str = "2.1 Menuiseries extérieures") -> list[Requirement]:
    text = f"# 2 Description des ouvrages\n\n## {heading}\n\n{body}\n"
    document, _ = parse_document(text.encode(), "cctp.md")
    return extract_with_rules(chunk_document(document))


def _values(reqs: list[Requirement], field: SpecField) -> set[str]:
    return {r.value for r in reqs if r.field == field}


def _numbers(reqs: list[Requirement], field: SpecField) -> set[float]:
    return {r.numeric_value for r in reqs if r.field == field and r.numeric_value is not None}


def test_a_code_range_gives_both_ends() -> None:
    reqs = _extract(
        "Les ouvrages respecteront les normes NF P 26-401 à 405.\n\n"
        "Essais selon la norme NF P 26-310 à 300 Pa."
    )
    assert _values(reqs, F.STANDARDS) == {"NF P 26-401", "NF P 26-405", "NF P 26-310"}


def test_a_code_s_alias_in_brackets_is_no_other_code() -> None:
    reqs = _extract(
        "Les ouvrages respecteront la norme NF P 26-310 (DTU 44.2).\n\n"
        "Mise en œuvre selon le DTU 39 (NF P 78-201)."
    )
    assert _values(reqs, F.STANDARDS) == {"NF P 26-310", "DTU 39"}


def test_afnor_standards_in_dotted_spaced_and_glued_forms() -> None:
    reqs = _extract(
        "Les ouvrages respecteront notamment :\n\n"
        "- NF.P 08.322 : essais de résistance au vent\n"
        "- N.F. P 26 102 : crémones\n"
        "- NFP 01-010 : déclaration environnementale\n"
        "- NF EN 14351-1 et NF D.T.U. 34.1 P1-1\n"
        "- Règles NV 65 et N 84 modifiées\n\n"
        "Barre anti-panique conforme à la norme EN 1125."
    )
    found = " | ".join(sorted(_values(reqs, F.STANDARDS)))
    for want in ("08.322", "26 102", "01-010", "14351-1", "34.1", "NV 65", "N 84", "EN 1125"):
        assert want in found, (want, found)


def test_solar_and_light_factors_written_as_swc_and_tl_global() -> None:
    reqs = _extract(
        "Fenêtres PVC : Uw : 1,40 W/m².K SWC (facteur solaire hiver sans protection) = 0,38 "
        "SW (facteur solaire avec protection) = 0,25 TL global : 0,55\n\n"
        "Performances à obtenir : coefficient Uw moyen < 1,30 W/m².K"
    )
    assert _numbers(reqs, F.SW) == {0.38, 0.25}
    assert _numbers(reqs, F.TLW) == {0.55}
    assert _numbers(reqs, F.UW) == {1.4, 1.3}


def test_facade_db_kept_apart_from_box_and_inlet_db() -> None:
    reqs = _extract(
        "Isolement minimal de façade : 30 d(B) à 38 d(B), selon étude acoustique.\n\n"
        "- Façades à 35 dB DnTA,tr - 35 dB Châssis vitrés RA, tr (Rw+Ctr) - 35 dB "
        "Coffres de volets roulants sans EA Dn,e,w + Ctr ≥ 48 dB "
        "Entrées d'air dans châssis Dn,e,w + Ctr ≥ 39 dB"
    )
    # facade values plus the shutter box's own Dn,e,w; never the inlet's 39 dB
    assert _numbers(reqs, F.ACOUSTIC) == {30, 35, 38, 48}
    assert "39 dB" in _values(reqs, F.AIR_INLETS)


def test_shutter_box_rating_under_a_shutter_heading() -> None:
    reqs = _extract(
        "Performance acoustique\n\nDne,w,Ctr = 45 dB\n\n"
        "Coffres : Dn,e,w + Ctr ≥ 47 à 42 dB suivant façades (sans entrée d'air)",
        heading="2.3 Volets roulants",
    )
    assert _numbers(reqs, F.ACOUSTIC) == {45, 47, 42}


def test_finishes_and_named_colours() -> None:
    reqs = _extract(
        "Menuiseries en PVC plaxé, teintées dans la masse, coloris RAL Gris 7007.\n\n"
        "Traitement par thermolaquage, teinte Canon de fusil.\n\n"
        "Lame finale en aluminium laqué."
    )
    finishes = _values(reqs, F.FINISH)
    assert {"plaxé", "teinté dans la masse", "thermolaquage"} <= finishes
    assert "laqué" not in finishes  # a shutter slat, not the joinery
    colours = _values(reqs, F.COLOR)
    assert "gris RAL 7007" in colours
    assert any("canon de fusil" in c.lower() for c in colours)


def test_type_x_ou_equivalent_follows_the_subject() -> None:
    reqs = _extract(
        "Allège en vitrage anti-chute de type STADIP PROTECT de chez Verrier ou équivalent.\n\n"
        "Crémone encastrée type FERCO ou équivalent.\n\n"
        "Coffres acoustiques de type COFFRAX de chez Fabricant ou équivalent.\n\n"
        "Profilés de type Gamme Confort 70 ou équivalent."
    )
    assert any("STADIP" in v for v in _values(reqs, F.SAFETY_GLAZING))
    assert any("FERCO" in v for v in _values(reqs, F.HARDWARE))
    assert any("COFFRAX" in v for v in _values(reqs, F.SHUTTERS))
    profiles = _values(reqs, F.PROFILE_SYSTEM)
    assert any("Confort 70" in v for v in profiles)
    assert not any(word in v for v in profiles for word in ("STADIP", "FERCO", "COFFRAX"))


def test_glazing_hardware_and_opening_wordings() -> None:
    reqs = _extract(
        "Vitrage sablé en salle de bains, double vitrage avec remplissage argon.\n\n"
        "Vitrage feuilleté STADIP PROTECT 44.2 pour les allèges, vitrage anti-effraction au RDC.\n\n"
        "Ferrage par fiches bichromatées, tringlerie dissimulée, ferme-porte hydraulique et ventouses 300 daN.\n\n"
        "Ouverture oscillo-battante pour les cuisines, portes battantes motorisées en hall."
    )
    assert {"sablé", "argon"} <= {v.split()[-1] for v in _values(reqs, F.GLAZING_TYPE)}
    safety = " | ".join(_values(reqs, F.SAFETY_GLAZING))
    assert "44.2" in safety and "effraction" in safety
    hardware = " | ".join(_values(reqs, F.HARDWARE)).lower()
    for want in ("fiches", "tringlerie", "ferme-porte", "ventouses"):
        assert want in hardware, (want, hardware)
    openings = " | ".join(_values(reqs, F.OPENING_TYPE)).lower()
    assert "oscillo-battante" in openings and "portes battantes motorisées" in openings


def test_marks_classes_and_dated_texts() -> None:
    reqs = _extract(
        "Les volets roulants répondront à la NF Fermeture, classement VEMCROS : V*4 E*2 M*1 CROS*1.\n\n"
        "Certificat d'essais CERFF et joints labellisés SNJF ; serrures A2P.\n\n"
        "Circulaire interministérielle n°2007-053 du 30 novembre 2007 relative à l'accessibilité."
    )
    certs = " | ".join(_values(reqs, F.CERTIFICATIONS))
    for want in ("NF Fermeture", "VEMCROS", "CERFF", "SNJF", "A2P"):
        assert want in certs, (want, certs)
    assert _values(reqs, F.SECURITY_CLASS) == {"V*4 E*2 M*1 CROS*1"}  # A2P is a mark
    assert "circulaire n° 2007-053 du 30 novembre 2007" in {
        v.lower() for v in _values(reqs, F.REGULATION)
    }


def test_fire_class_read_under_a_fire_heading() -> None:
    reqs = _extract("Les menuiseries PVC sont M1 ou M2 au maximum.", heading="2.2 Tenue au feu")
    assert {"M1", "M2"} <= _values(reqs, F.FIRE_RATING)


def test_precision_reference_lists_and_works_outside_the_lot() -> None:
    reqs = _extract(
        "- NF P 78-303 Verre feuilleté pour vitrage de bâtiment\n"
        "- N.F. P 26 303 Crémone : caractéristiques et essais\n\n"
        "Ne font pas partie du présent lot :\n"
        "- l'exécution des seuils de portes-fenêtres et des appuis\n"
        "- les serrures des portes palières\n\n"
        "Conformément à la réglementation, les poignées seront placées entre 0,90 m et 1,30 m.\n\n"
        "Poignée laquée blanc placée entre 0,90 m et 1,30 m du sol."
    )
    assert not _values(reqs, F.SAFETY_GLAZING)
    hardware = " | ".join(_values(reqs, F.HARDWARE)).lower()
    assert "crémone" not in hardware and "serrure" not in hardware
    assert hardware.count("poign") == 1  # the handle spec, not the regulatory note
    assert not any(v.lower().startswith("seuil") for v in _values(reqs, F.ACCESSIBILITY))
    assert any("0,90 m" in v for v in _values(reqs, F.ACCESSIBILITY))


def test_precision_no_free_text_catch_alls() -> None:
    reqs = _extract(
        "Les entrées d'air devront être prises en compte par l'entreprise.\n\n"
        "Les calfeutrements seront soignés et conformes aux règles de l'art.\n\n"
        "- DTU 36.1 : Menuiseries en bois\n\n"
        "Isolation de la trappe par panneau de laine de roche de type Isolax ou équivalent."
    )
    assert not _values(reqs, F.AIR_INLETS)
    assert not _values(reqs, F.INSTALLATION)
    assert "Bois" not in _values(reqs, F.FRAME_MATERIAL)
    assert not _values(reqs, F.PROFILE_SYSTEM)


def test_values_end_on_a_whole_word() -> None:
    reqs = _extract(
        "Profilés PVC à 5 chambres minimum, renforts acier galvanisé, type Gamme Panoramique "
        "ou techniquement équivalent."
    )
    for value in _values(reqs, F.PROFILE_SYSTEM):
        assert not value.endswith(("Pan", "Panora")), value
    assert any("Panoramique" in v for v in _values(reqs, F.PROFILE_SYSTEM))


def test_bare_numbers_continue_a_list_of_european_standards() -> None:
    reqs = _extract(
        "Les menuiseries seront conformes au NF DTU 36.5 et aux normes "
        "EN 12207, 12208 et 12210 ; la norme 1990 de référence est citée pour mémoire."
    )
    found = _values(reqs, F.STANDARDS)
    assert {"EN 12208", "EN 12210"} <= found, found
    assert "EN 1990" not in found


def test_a_list_of_standards_repeats_the_prefix_of_its_first_code() -> None:
    reqs = _extract("Classement AEV selon les normes NF EN 12207, 12208 et 12210.")
    found = _values(reqs, F.STANDARDS)
    assert {"NF EN 12207", "NF EN 12208", "NF EN 12210"} <= found, found
    assert not {"EN 12208", "EN 12210"} & found, found


def test_accessibility_range_keeps_both_bounds() -> None:
    reqs = _extract("Les poignées seront placées entre 0,90 m et 1,30 m du sol fini (PMR).")
    assert any("0,90 m et 1,30 m" in v for v in _values(reqs, F.ACCESSIBILITY))


def test_materials_are_named_in_french() -> None:
    reqs = _extract("Fenêtres en bois-aluminium, portes-fenêtres en bois massif.")
    assert {"Bois-aluminium", "Bois"} <= _values(reqs, F.FRAME_MATERIAL)


def test_standards_with_spaced_numbers_and_part_suffixes() -> None:
    reqs = _extract(
        "Essais selon les normes EN 12 207 - EN 12 208 - EN 12 210.\n\n"
        "Mise en oeuvre conforme au DTU 36-1 et au DTU 39."
    )
    found = " | ".join(sorted(_values(reqs, F.STANDARDS)))
    for want in ("EN 12 207", "EN 12 208", "EN 12 210", "DTU 36-1", "DTU 39"):
        assert want in found, (want, found)


def test_shutter_box_form_and_drive_outside_the_clause_window() -> None:
    reqs = _extract(
        "Les coffres monoblocs de volets roulants seront isolés.\n\n"
        "Les volets roulants seront à lames PVC double paroi de 8 mm, coulissant dans des "
        "coulisses aluminium, et s'enroulant sur un axe acier à l'aide d'un mécanisme de treuil.\n\n"
        "Manœuvre manuelle par tringle sauf dans les chambres PMR où les volets seront motorisés."
    )
    found = " | ".join(sorted(_values(reqs, F.SHUTTERS)))
    for want in ("monoblocs", "treuil", "tringle", "motorisés"):
        assert want in found, (want, found)


def test_shutter_drive_words_need_a_shutter_subject() -> None:
    reqs = _extract("Les menuiseries seront livrées avec une radio de chantier et des sangles.")
    assert not _values(reqs, F.SHUTTERS)


def test_a_shutter_named_in_two_words_is_named_in_passing() -> None:
    def shutters(body: str) -> set[str]:
        return _values(_extract(body, "4.2 Occultations"), F.SHUTTERS)

    assert not shutters("Les BSO des bureaux recevront une commande groupée.") & {"BSO"}
    assert "volets roulants" not in shutters("Les volets roulants seront posés après enduit.")
    assert "Volets roulants à lames aluminium double paroi" in shutters(
        "Volets roulants à lames aluminium double paroi."
    )


def test_a_shutter_box_is_read_by_its_kind_and_once_in_its_shutter() -> None:
    def boxes(body: str) -> set[str]:
        said = _values(_extract(body, "4.2 Occultations"), F.SHUTTERS)
        return {v for v in said if v.lower().startswith(("coffre", "manivelle"))}

    assert boxes("Chaque volet motorisé aura une manivelle de secours.") == {"manivelle de secours"}
    assert boxes("Coffre intérieur anodisé sous le linteau.") == {"Coffre intérieur anodisé"}
    assert boxes("Coffres et coulisses en PVC blanc.") == {"Coffres et coulisses en PVC"}
    assert boxes("Coffre (autoportant) en acier laqué.") == {"Coffre (autoportant) en acier laqué"}
    # a box named with no kind is no box spec
    assert not boxes("Le coffre recevra la lame finale du tablier.")
    # the box of a shutter's own clause is read with that shutter, not again alone
    assert not boxes("Volets roulants à lames aluminium, coffre tunnel isolé, manœuvre par sangle.")


def test_an_installation_part_named_with_its_metal_is_the_article_s() -> None:
    reqs = _extract(
        "Les bavettes seront remplacées par des matériaux neufs.\n\n"
        "Bavettes en zinc naturel sur les appuis existants.",
        heading="3.2 Pose des menuiseries",
    )
    assert _values(reqs, F.INSTALLATION) == {"Bavettes en zinc naturel sur les appuis existants"}


def test_a_sealant_is_read_by_its_kind_or_how_it_is_laid() -> None:
    def sealing(body: str) -> set[str]:
        return _values(_extract(body, "3.2 Pose des menuiseries"), F.INSTALLATION)

    assert sealing("Calfeutrement des dormants au mastic de type polyuréthane.") == {
        "mastic de type polyuréthane"
    }
    assert sealing("Mastic coupe-feu entre dormant et maçonnerie.") == {
        "Mastic coupe-feu entre dormant et maçonnerie"
    }
    assert sealing("Joint à la pompe en périphérie des dormants.") == {
        "Joint à la pompe en périphérie des dormants"
    }


def test_generic_heads_keep_distinct_values_in_one_article() -> None:
    reqs = _extract(
        "Les baies du rez-de-chaussée recevront des volets battants à lames.\n\n"
        "Les volets roulants seront à lames aluminium et coffre intérieur isolé.\n\n"
        "- Pose en applique intérieure avec tapées d'isolation rapportées\n"
        "- Pose en tunnel pour les baies du rez-de-chaussée"
    )
    shutters = " | ".join(_values(reqs, F.SHUTTERS))
    assert "volets battants" in shutters and "volets roulants" in shutters, shutters
    installs = " | ".join(_values(reqs, F.INSTALLATION))
    assert "applique" in installs and "tunnel" in installs, installs


def test_inlet_locations_listed_under_an_inlet_article() -> None:
    reqs = _extract(
        "Implantation :\n\n- intégrées dans les coffres de VR du séjour\n- intégrées dans les traverses hautes",
        heading="2.4 Entrées d'air",
    )
    inlets = " | ".join(_values(reqs, F.AIR_INLETS))
    assert "coffres de VR" in inlets and "traverses hautes" in inlets, inlets


def test_afnor_references_without_the_nf_prefix_and_cstb_guides() -> None:
    reqs = _extract(
        "Documents de référence :\n\n"
        "- XP P 20-650 Fenêtres : pose des ouvrages\n"
        "- Règles de calcul du vent (D.T.U. P 06.011)\n"
        "- Règles neige et vent, normes P 06-006 et suivantes\n"
        "- Cahier du CSTB n° 3521 relatif aux menuiseries\n"
        "- NF DTU 37.1 (P24-203) : Menuiseries métalliques"
    )
    found = " | ".join(sorted(_values(reqs, F.STANDARDS)))
    for want in ("20-650", "06.011", "06-006", "Cahier du CSTB 3521", "DTU 37.1"):
        assert want in found, (want, found)
    assert "P24-203" not in found  # the DTU's own AFNOR alias, not another standard


def test_marks_with_their_scope_and_acotherm_classes() -> None:
    reqs = _extract(
        "Les fermetures bénéficieront de la marque NF, et les volets de la marque NF Fermetures.\n\n"
        "Profilés sous certification NF/CSTBât, classement Acotherm AC1 Th8 au minimum."
    )
    certs = " | ".join(sorted(_values(reqs, F.CERTIFICATIONS)))
    for want in ("marque NF Fermetures", "NF/CSTBât", "AC1 Th8"):
        assert want in certs, (want, certs)


def test_gas_filling_listed_under_a_glazing_make_up() -> None:
    reqs = _extract(
        "Composition des doubles vitrages :\n\n- Verre extérieur de 4 mm\n- Gaz krypton entre les verres"
    )
    types = " | ".join(_values(reqs, F.GLAZING_TYPE)).lower()
    assert "krypton" in types, types


def test_gas_word_far_from_any_glazing_is_ignored() -> None:
    reqs = _extract("Soudure des renforts sous protection argon en atelier.")
    assert not _values(reqs, F.GLAZING_TYPE)


def test_thermal_break_said_of_the_joinery() -> None:
    reqs = _extract(
        "Les fenêtres seront en aluminium à rupture de pont thermique.\n\n"
        "Les coffres de volets seront à rupture de pont thermique."
    )
    profiles = [r for r in reqs if r.field == F.PROFILE_SYSTEM]
    assert any("rupture de pont thermique" in r.value for r in profiles), profiles
    # the shutter box sentence is not about the profiles
    assert all(r.citation and "coffres" not in r.citation.quote for r in profiles)
    only_box = _extract("Les coffres de volets seront à rupture de pont thermique.")
    assert not _values(only_box, F.PROFILE_SYSTEM)


def test_white_named_on_the_material() -> None:
    reqs = _extract("Les menuiseries des façades arrière seront en PVC blanc.")
    assert any("blanc" in v for v in _values(reqs, F.COLOR))
    handles = _extract("Poignées en PVC blanc sur toutes les fenêtres.")
    assert not _values(handles, F.COLOR)  # a handle's colour is not the joinery's


def test_shutter_maker_named_under_a_shutter_heading() -> None:
    reqs = _extract(
        "Les volets pleins seront fournis de chez Menuisol, finition lasurée.",
        heading="2.6 Volets battants",
    )
    assert "Menuisol" in _values(reqs, F.SHUTTERS)
    elsewhere = _extract("Fourniture de joints de chez Menuisol pour les dormants.")
    assert not _values(elsewhere, F.SHUTTERS)


def test_glazing_unit_total_thickness() -> None:
    reqs = _extract("Vitrage isolant de 28 mm d'épaisseur pour les baies du séjour.")
    assert "28 mm" in _values(reqs, F.GLAZING_COMPOSITION)
    gap = _extract("Double vitrage avec une lame d'air de 16 mm d'épaisseur.")
    assert "16 mm" not in _values(gap, F.GLAZING_COMPOSITION)  # the gap, not the unit


def test_unit_m2_is_no_fire_class() -> None:
    reqs = _extract(
        "Réaction au feu : les panneaux auront une résistance thermique R ≥ 2 M2.K/W.",
        heading="3 Sécurité incendie",
    )
    assert "M2" not in _values(reqs, F.FIRE_RATING)
    fire = _extract("Les menuiseries PVC seront classées M1.", heading="3 Sécurité incendie")
    assert "M1" in " ".join(_values(fire, F.FIRE_RATING))


def test_frame_material_ignores_hinges_added_frames_and_interior_joinery() -> None:
    for text in (
        "Les paumelles des fenêtres seront en aluminium.",
        "Bâti bois rapporté autour des châssis existants.",
        "Les menuiseries intérieures seront en bois.",
    ):
        assert not _values(_extract(text), F.FRAME_MATERIAL), text
    assert _values(_extract("Les fenêtres seront en aluminium."), F.FRAME_MATERIAL)


def test_frame_material_is_not_the_material_of_a_part() -> None:
    for text in (
        "Les fenêtres auront un joint d'étanchéité en PVC.",
        "Les menuiseries recevront des bavettes en aluminium.",
        "Les châssis seront posés avec des tablettes PVC.",
        "Le thermolaquage sur aluminium des fenêtres sera garanti dix ans.",
    ):
        assert not _values(_extract(text), F.FRAME_MATERIAL), text
    sealing = "La bande sera compatible avec les menuiseries PVC et bois."
    assert not _values(_extract(sealing, heading="2.4 Produits d'étanchéité"), F.FRAME_MATERIAL)
    assert _values(_extract(sealing), F.FRAME_MATERIAL)
    for text in (
        "Menuiseries PVC à joint d'étanchéité.",
        "Les menuiseries avec joints seront en aluminium.",
    ):
        assert _values(_extract(text), F.FRAME_MATERIAL), text


def test_no_value_from_a_standard_s_title_in_a_run_on_list() -> None:
    listed = _extract(
        "Documents de référence : NF DTU 36.5 (P20-201) de 2010 : Mise en œuvre des fenêtres "
        "et portes extérieures NF DTU 36.5 (annexe) de 2012 : Fenêtres en rénovation sur "
        "dormant existant NF DTU 39 (P78-201) de 2006 : Travaux de vitrerie"
    )
    assert not _values(listed, F.INSTALLATION)
    fitting = _extract("Les fenêtres seront posées en rénovation sur dormant existant.")
    assert _values(fitting, F.INSTALLATION)
    # a requirement after the standards it follows is still read
    glass = _extract(
        "Les vitrages seront conformes aux normes NF EN 12150 et NF EN 14449 : "
        "verre feuilleté 44.2 en allège."
    )
    assert _values(glass, F.SAFETY_GLAZING)


def test_opaque_wall_is_no_glazing() -> None:
    assert not _values(
        _extract("Remplissage du châssis par une paroi opaque sous le vitrage."), F.GLAZING_TYPE
    )
    assert _values(_extract("Vitrage opaque pour les salles de bains."), F.GLAZING_TYPE)


def test_panic_device_bolt_is_no_opening_type() -> None:
    reqs = _extract("Les portes recevront un dispositif anti-panique à pêne coulissant.")
    assert not _values(reqs, F.OPENING_TYPE)


def test_safety_stay_keeps_its_qualifier() -> None:
    reqs = _extract("Les ouvrants à soufflet seront équipés de compas de sécurité.")
    assert "compas de sécurité" in _values(reqs, F.HARDWARE)


def test_standard_family_without_number_is_no_reference() -> None:
    found = _values(_extract("Normes de la série NF.P 26 et norme NF P 20-302."), F.STANDARDS)
    assert any("20" in v and "302" in v for v in found), found
    assert not any(v.replace(".", " ").split()[-1] == "26" for v in found), found


def test_glass_set_in_a_rebate_is_no_installation() -> None:
    glass = _extract("Le vitrage sera posé en feuillure avec parcloses clippées.")
    assert not _values(glass, F.INSTALLATION)
    frame = _extract("Les fenêtres seront posées en feuillure de maçonnerie.")
    assert _values(frame, F.INSTALLATION)


def test_hardware_values_end_before_a_second_part_and_keep_the_maker() -> None:
    reqs = _extract(
        "Condamnation par crémone encastrée avec poignée à lever en fourche.\n\n"
        'Crémone "pompier" en applique sur vantail semi-fixe.'
    )
    hardware = _values(reqs, F.HARDWARE)
    assert any(v.lower().startswith("poignée à lever") for v in hardware), hardware
    assert not any("crémone" in v.lower() and "poignée" in v.lower() for v in hardware), hardware
    assert any(v.startswith("Crémone pompier") for v in hardware), hardware  # no quotes
    supplier = _values(
        _extract("Poignée de manceuvre laquée des Ets Durand ou équivalent."), F.HARDWARE
    )
    # OCR slip mended; the maker identifies the part, "ou équivalent" does not
    assert "Poignée de manœuvre laquée des Ets Durand" in supplier, supplier


def test_hardware_parts_named_in_a_fitting_list() -> None:
    reqs = _extract(
        "- Béquille sur rosette laquée, demi-cylindre de sûreté\n"
        "- Crémone périphérique à rouleaux, support d'angle et compas de sécurité\n"
        "- Bandeau avec sélecteur de vantail, contacteur à clef et bandeaux ventouses\n"
        "- Butées de porte, aile de préhension sur l'ouvrant, ferrures inox"
    )
    hardware = " | ".join(_values(reqs, F.HARDWARE)).lower()
    for want in (
        "rosette",
        "cylindre",
        "support d'angle",
        "sélecteur de vantail",
        "contacteur à clef",
        "bandeaux ventouses",
        "butées",
        "aile de préhension",
        "ferrures",
    ):
        assert want in hardware, (want, hardware)


def test_a_part_named_by_one_word_needs_the_words_that_describe_it() -> None:
    def hardware(body: str) -> set[str]:
        return _values(_extract(body), F.HARDWARE)

    # named alone, in passing, a one-word part is no requirement
    assert not hardware("Plan de clés commun aux serrures, aux cylindres et aux verrous.")
    assert not hardware("Les verrous et pièces de rechange.")
    assert hardware("Gâches électriques à rupture.") == {"Gâches électriques à rupture"}
    # both ends of one part, a count and the system it belongs to are the part's own words
    assert hardware("Verrous à levier en partie haute et basse.") == {
        "Verrous à levier en partie haute et basse"
    }
    assert hardware("Gâches haut et bas en inox.") == {"Gâches haut et bas en inox"}
    assert hardware("Porte de hall avec 3 ventouses de 500 daN.") == {"3 ventouses de 500 daN"}
    assert not hardware("Fourniture de 8 butoirs.")
    assert not hardware("Prévoir 10 cylindres et 30 clés.")
    assert hardware("Système de condamnation par clé sur chaque vantail.") == {
        "Système de condamnation par clé sur chaque vantail"
    }


def test_a_part_named_for_what_is_done_with_it_is_named_in_passing() -> None:
    def hardware(body: str) -> set[str]:
        return _values(_extract(body), F.HARDWARE)

    # what is done with it, a clause about it, another trade's wiring
    for body in (
        "Les cylindres devant équiper les locaux techniques seront commandés en fin de chantier.",
        "Chaque cylindre qui sera remis au maître d'ouvrage portera une étiquette.",
        "Les ventouses mises en œuvre par l'électricien seront testées.",
        "Raccordement électrique des gâches à rupture par le lot courants faibles.",
    ):
        assert not hardware(body), body
    # the part described after it is still read
    assert hardware("Serrures prévues au présent lot : serrure 3 points à relevage.") == {
        "serrure 3 points à relevage"
    }


def test_a_shutter_only_mentioned_is_no_shutter_spec() -> None:
    def shutters(body: str) -> set[str]:
        return _values(_extract(body), F.SHUTTERS)

    # the subject of a statement, what a price covers, a removal, a rating, another lot's work
    for body in (
        "Les volets roulants sont à la charge du lot électricité pour leur raccordement.",
        "Les volets roulants des chambres seront conformes à la norme.",
        "Le prix comprend la fourniture des volets roulants et de leurs coulisses.",
        "Dépose et évacuation des stores vénitiens.",
        "Classement au vent des volets roulants : classe 4.",
        "Les volets roulants des baies du séjour respecteront la norme.",
        "Volets roulants justifiant d'un essai au vent.",
        "Habillage intérieur des coffres de volets roulants.",
    ):
        assert not shutters(body), body
    # words that describe it before the verb still name one
    assert shutters("Les volets roulants électriques seront conformes à la norme.") == {
        "volets roulants électriques"
    }
    # what it is made of or how it works still describes it, up to a statement
    assert "volets roulants seront à lames aluminium" in shutters(
        "Les volets roulants seront à lames aluminium."
    )
    assert "Volets roulants électriques à lames aluminium double paroi" in shutters(
        "Volets roulants électriques à lames aluminium double paroi, qui seront conformes à la "
        "norme."
    )


def test_a_part_s_description_goes_on_past_a_comma_ou_or_avec() -> None:
    def hardware(body: str) -> set[str]:
        return _values(_extract(body), F.HARDWARE)

    # what is done to it, its finish, the same part told two ways, a component of it
    assert hardware("Paumelles à visser réglables, anti-dégondage.") == {
        "Paumelles à visser réglables, anti-dégondage"
    }
    assert hardware("Poignées de tirage en inox, finition brossée, sur chaque vantail.") == {
        "Poignées de tirage en inox, finition brossée"
    }
    assert hardware("Crémone à 2 ou 3 points selon la hauteur.") == {"Crémone à 2 ou 3 points"}
    assert hardware("Ferme-porte avec arrêt à 90°.") == {"Ferme-porte avec arrêt à 90°"}
    # another part after the comma is a value of its own
    assert hardware("Paumelles en acier, poignées en aluminium.") == {
        "Paumelles en acier",
        "poignées en aluminium",
    }


def test_a_part_ends_at_the_next_part_s_capital_and_keeps_its_bracket_note() -> None:
    def hardware(body: str) -> set[str]:
        return _values(_extract(body), F.HARDWARE)

    # two lines of a list run together: the capital starts the next part
    assert hardware("Cylindre européen sur passe générale Béquille double en inox brossé.") == {
        "Cylindre européen sur passe générale",
        "Béquille double en inox brossé",
    }
    # a note in brackets is the part's own, commas and all
    assert hardware("Serrure multipoints (3 points, type ACME ou équivalent).") == {
        "Serrure multipoints (3 points, type ACME ou équivalent)"
    }
    # a note on who supplies it says nothing about the part
    assert hardware("Serrure 3 points (fournie et posée par le lot 05) sur les portes.") == {
        "Serrure 3 points"
    }


def test_a_part_named_for_its_upkeep_is_no_part_spec() -> None:
    for body in (
        "Graissage annuel des crémones et des paumelles.",
        "Lubrifier les ferme-portes avant la réception.",
        "Maintenance des ferme-portes pendant l'année de parfait achèvement.",
    ):
        assert not _values(_extract(body), F.HARDWARE), body
    # a part that serves the upkeep is still a part
    served = _extract(
        "Programmateur à boutons avec relevé des défauts pour la maintenance.",
        "3.2 Porte automatique du hall",
    )
    assert any(v.startswith("Programmateur") for v in _values(served, F.HARDWARE))


def test_how_a_part_moves_is_no_opening_type() -> None:
    for body in (
        "Manœuvre par tringles coulissantes dans une rainure du dormant.",
        "Ferme-porte à bras coulissant pour les portes du hall.",
    ):
        assert not _values(_extract(body), F.OPENING_TYPE), body
    assert _values(
        _extract("Ferrures oscillo-battantes sur fenêtres coulissantes."), F.OPENING_TYPE
    ) == {"coulissantes"}


def test_a_set_ends_where_its_parts_are_listed() -> None:
    hardware = _values(
        _extract(
            "Garniture de porte en inox brossé comprenant béquilles doubles, cylindre européen "
            "et bouton moleté."
        ),
        F.HARDWARE,
    )
    assert "Garniture de porte en inox brossé" in hardware
    assert "bouton moleté" in hardware
    assert not any("comprenant" in v for v in hardware)
    # a choice said after the listed parts is the set's, not its last part's
    listed = _values(
        _extract(
            "Ensemble de quincaillerie comprenant : poignée de tirage, cylindre de sûreté, "
            "modèle au choix de l'architecte."
        ),
        F.HARDWARE,
    )
    assert "cylindre de sûreté" in listed
    assert not any("choix" in v for v in listed)


def test_a_finish_label_keeps_its_class_and_a_coating_where_it_is_done() -> None:
    finish = _values(
        _extract(
            "Profilés en aluminium thermolaqué d'usine, label Qualicoat classe 2.\n\n"
            "Laquage polyester label QUALICOAT SEASIDE."
        ),
        F.FINISH,
    )
    assert {
        "thermolaqué d'usine",
        "label Qualicoat classe 2",
        "Laquage polyester label QUALICOAT SEASIDE",
    } <= finish


def test_a_step_before_or_after_a_coating_names_no_finish() -> None:
    assert not _values(
        _extract(
            "Les profilés seront dégraissés et chromatés avant le thermolaquage.\n\n"
            "Les retouches après laquage restent à la charge du titulaire."
        ),
        F.FINISH,
    )
    assert "thermolaqué" in _values(_extract("Profilés thermolaqués."), F.FINISH)


def test_a_warranty_on_a_coating_names_no_finish() -> None:
    assert not _values(
        _extract("La garantie du thermolaquage contre le farinage sera de dix ans."), F.FINISH
    )
    assert not _values(
        _extract("Une garantie décennale sera donnée sur le laquage des profilés."), F.FINISH
    )


def test_a_warranty_said_beside_a_finish_keeps_the_finish() -> None:
    assert {"thermolaqué", "label Qualicoat"} <= _values(
        _extract(
            "Profilés thermolaqués, label Qualicoat, avec une garantie de dix ans contre le "
            "farinage."
        ),
        F.FINISH,
    )
    assert "label Qualimarine" in _values(
        _extract("Menuiseries en aluminium, label Qualimarine, garantie décennale comprise."),
        F.FINISH,
    )


def test_a_finish_said_in_full_elsewhere_is_said_once() -> None:
    text = (
        "# 2 Menuiseries extérieures\n\n## 2.1 Généralités\n\n"
        "Profilés thermolaqués, label Qualicoat.\n\n## 2.2 Fenêtres\n\n"
        "Fenêtres en aluminium thermolaquées d'usine, label Qualicoat classe 2.\n"
    )
    document, _ = parse_document(text.encode(), "cctp.md")
    finish = _values(extract_with_rules(chunk_document(document)), F.FINISH)
    assert {"label Qualicoat classe 2", "thermolaqué d'usine"} <= finish
    assert not {"label Qualicoat", "thermolaqué"} & finish


def test_a_management_system_is_a_certification_and_a_german_iso_code_is_whole() -> None:
    reqs = _extract("Le fabricant sera certifié ISO 14001. Calcul selon DIN ISO 10077-2.")
    assert "ISO 14001" in _values(reqs, F.CERTIFICATIONS)
    assert _values(reqs, F.STANDARDS) == {"DIN ISO 10077-2"}


def test_a_certification_said_in_full_elsewhere_is_said_once() -> None:
    text = (
        "# 2 Menuiseries extérieures\n\n## 2.1 Généralités\n\n"
        "Les menuiseries bénéficieront d'un Avis Technique du CSTB en cours de validité.\n\n"
        "## 2.2 Fenêtres\n\nFenêtres en PVC sous Avis Technique.\n"
    )
    document, _ = parse_document(text.encode(), "cctp.md")
    found = _values(extract_with_rules(chunk_document(document)), F.CERTIFICATIONS)
    assert "Avis Technique du CSTB" in found
    assert "Avis Technique" not in found


def test_a_standard_or_a_mark_said_with_its_nf_prefix_elsewhere_is_said_once() -> None:
    text = (
        "# 2 Menuiseries extérieures\n\n## 2.1 Généralités\n\n"
        "Pose conforme au NF DTU 36.5, profilés certifiés NF-CSTBat.\n\n"
        "## 2.2 Fenêtres\n\nFenêtres posées selon le DTU 36.5, certifiées CSTBat.\n"
    )
    document, _ = parse_document(text.encode(), "cctp.md")
    reqs = extract_with_rules(chunk_document(document))
    assert _values(reqs, F.STANDARDS) == {"NF DTU 36.5"}
    assert "CSTBat" not in _values(reqs, F.CERTIFICATIONS)


def test_a_device_named_by_a_compound_word_is_no_bare_part() -> None:
    hardware = _values(
        _extract(
            "Porte équipée d'une serrure 3 points et d'un ferme-porte.\n\n"
            "Ferrage par 3 paumelles avec système anti-fausse manœuvre et anti-pince-doigts."
        ),
        F.HARDWARE,
    )
    assert {"ferme-porte", "anti-pince-doigts"} <= hardware


def test_a_part_ends_before_the_statement_that_follows_its_colon() -> None:
    hardware = _values(
        _extract("Poignées de manœuvre des fenêtres : les poignées seront en aluminium."),
        F.HARDWARE,
    )
    assert "Poignées de manœuvre des fenêtres" in hardware
    assert not any(value.endswith("seront") for value in hardware)


def test_a_compound_device_described_elsewhere_or_a_maker_in_capitals_is_a_bare_name() -> None:
    text = (
        "# 2 Menuiseries extérieures\n\n## 2.1 Portes\n\n"
        "Porte équipée d'une serrure 3 points et d'un ferme-porte. Fabricants de référence : "
        "ROTO-MARTIN ou équivalent.\n\n## 2.2 Quincaillerie\n\n"
        "Ferme-porte hydraulique à bras compas, réglable en force.\n"
    )
    document, _ = parse_document(text.encode(), "cctp.md")
    hardware = _values(extract_with_rules(chunk_document(document)), F.HARDWARE)
    assert "Ferme-porte hydraulique à bras compas, réglable en force" in hardware
    assert not {"ferme-porte", "ROTO-MARTIN"} & hardware


def test_a_part_cut_by_its_window_keeps_its_measure_and_no_dangling_word() -> None:
    hardware = _values(
        _extract("Crémone à 2 points de fermeture en partie basse, 3 points au-delà de 2,40 m."),
        F.HARDWARE,
    )
    assert "Crémone à 2 points de fermeture en partie basse, 3 points au-delà de 2,40 m" in hardware
    assert not any(v.endswith((" de", " à", " et")) for v in hardware)


def test_a_part_keeps_its_size_force_count_and_alternatives() -> None:
    def hardware(body: str) -> set[str]:
        return _values(_extract(body), F.HARDWARE)

    for body, want in (
        (
            "Ferme-porte à glissière, de force 3 à 5, pour les portes du hall.",
            "Ferme-porte à glissière, de force 3 à 5",
        ),
        ("Poignée de tirage en inox, entraxe 300 mm.", "Poignée de tirage en inox, entraxe 300 mm"),
        (
            "Crémone à hauteur de manœuvre fixe ou variable.",
            "Crémone à hauteur de manœuvre fixe ou variable",
        ),
        ("Butoir mural ou au sol en inox.", "Butoir mural ou au sol en inox"),
        (
            "Barre anti-panique avec fermetures haute et basse.",
            "Barre anti-panique avec fermetures haute et basse",
        ),
        (
            "Paumelles réglables et renforcées, en inox.",
            "Paumelles réglables et renforcées, en inox",
        ),
        ("Trois paumelles par vantail.", "Trois paumelles par vantail"),
        ("Bâton de tirage en inox brossé.", "Bâton de tirage en inox brossé"),
    ):
        assert hardware(body) == {want}, body
    # a choice left on a part, a decimal height, a force with its figure, not without
    assert hardware("Poignées de tirage en inox, modèle au choix du maître d'œuvre.") == {
        "Poignées de tirage en inox, modèle au choix du maître d'œuvre"
    }
    assert hardware("Crémone à 2 points, 3 points au-delà de 2.20 m de hauteur.") == {
        "Crémone à 2 points, 3 points au-delà de 2.20 m de hauteur"
    }
    assert hardware("Paumelles en inox, de force adaptée au poids des vantaux.") == {
        "Paumelles en inox"
    }
    # two devices joined by "et" are two values
    assert "Système anti-fausse manœuvre" in hardware(
        "Système anti-fausse manœuvre et anti-pince-doigts sur les vantaux."
    )


def test_a_stop_on_a_shutter_slat_is_not_window_hardware() -> None:
    reqs = _extract("Une butée caoutchouc limite la course du tablier en position haute.")
    assert not _values(reqs, F.HARDWARE)


def test_shutter_drive_ends_before_its_scope_or_backup() -> None:
    reqs = _extract(
        "- Manœuvre électrique pour les baies du séjour avec manœuvre manuelle de secours.",
        heading="2.3 Volets roulants",
    )
    shutters = _values(reqs, F.SHUTTERS)
    # the backup drive is read on its own, and no value runs on past "pour …"
    assert any(v.startswith("manœuvre manuelle de secours") for v in shutters), shutters
    assert not any("pour les baies" in v for v in shutters), shutters
    alone = _values(_extract("- Manœuvre électrique pour les baies du séjour."), F.SHUTTERS)
    assert alone == {"Manœuvre électrique"}, alone


def test_comparable_splits_a_lone_letter_from_its_number() -> None:
    assert _comparable("NF P20-302") == _comparable("NF.P 20.302")
    assert "rc2" in _comparable("classe RC2")


def test_comparable_spaces_codes_and_european_numbers() -> None:
    assert _comparable("NF EN 14 024") == _comparable("NF EN 14024")
    assert _comparable("NF EN 12207") == _comparable("NF EN 12-207")
    assert _comparable("NV 65") == _comparable("NV65")
    assert _comparable("EI 30") == _comparable("EI30")
    assert _comparable("EN 12207") not in _comparable("EN 12208")
    assert _comparable("CTB – A") == _comparable("CTB - A")


def test_aev_classes_match_with_or_without_stars() -> None:
    def pred(value: str) -> Requirement:
        quote = Citation(chunk_id="c", quote=value, match_score=1.0)
        return Requirement(field=F.AEV, value=value, citation=quote)

    assert matches(pred("A*2 E*4 V*A2"), Expected(field=F.AEV, value="A2 E4 VA2"), strict=True)
    assert matches(
        pred("A*3 E*7B V*A3"), Expected(field=F.AEV, value="A*3 – E*7b – V*a3"), strict=True
    )
    assert not matches(
        pred("A*3 E*6B V*A3"), Expected(field=F.AEV, value="A*3 E*7B V*A3"), strict=True
    )


def test_fire_classes_as_resistance_degrees_and_euroclasses() -> None:
    reqs = _extract(
        "Porte pleine EI 30 à 1 vantail.\n\n"
        "Les vitrages seront de type coupe-feu (EI / 60).\n\n"
        "Performance incendie : E30, châssis fixes et CF1h.\n\n"
        "Baies PF ½ heure en façade.\n\n"
        "Classement de réaction au feu : B-s2,d0 ;"
    )
    fire = _values(reqs, F.FIRE_RATING)
    for want in ("EI 30", "EI 60", "E 30", "CF1h", "B-s2,d0"):
        assert want in fire, (want, fire)
    assert any(v.startswith("PF") for v in fire), fire
    assert not _values(_extract("Vitrage 4/16/4, épaisseur E 30 mm."), F.FIRE_RATING)


def test_standards_keep_prefix_part_and_amendment() -> None:
    reqs = _extract(
        "Normes de référence :\n\n"
        "- FD DTU 34.2 Volets\n"
        "- NF DTU 34.5 P2 - DTU 34.5 Travaux de bâtiment\n"
        "- NF EN 1991-1-4/NA\n"
        "- XP P20-650-1\n"
        "- NF C 15-100\n"
        "- DIN 18055 et ENV 13050\n"
        "- Règles NV 65 et NV 84"
    )
    std = _values(reqs, F.STANDARDS)
    for want in (
        "FD DTU 34.2",
        "NF DTU 34.5 P2",
        "NF EN 1991-1-4/NA",
        "XP P20-650-1",
        "NF C 15-100",
        "DIN 18055",
        "ENV 13050",
        "NV 84",
    ):
        assert want in std, (want, std)
    assert "DTU 34.2" not in std and "DTU 34.5" not in std, std


def test_standards_lists_repeat_the_first_prefix() -> None:
    reqs = _extract(
        "Les ouvrages seront conformes aux normes NF P 85-530/540/541, "
        "aux D.T.U. n° 39.1, 39.4 et 36.1 et aux normes NFP 08.301 et 302."
    )
    std = _values(reqs, F.STANDARDS)
    for want in (
        "NF P 85-530",
        "NF P 85-540",
        "NF P 85-541",
        "D.T.U. n° 39.4",
        "D.T.U. n° 36.1",
        "NFP 08.302",
    ):
        assert want in std, (want, std)
    lone = _values(_extract("Pose selon le DTU 36.5 et 400 m2 de façade."), F.STANDARDS)
    assert lone == {"DTU 36.5"}, lone


def test_standards_skip_aliases_and_index_codes() -> None:
    reqs = _extract(
        "Etanchéité selon le DTU 44.1 (NF P85-210-1) et le DTU 44.1 (FD P85-210-3).\n\n"
        "Norme NF EN 12207 (Indice de classement : P20-302)."
    )
    std = _values(reqs, F.STANDARDS)
    assert "DTU 44.1" in std and "NF EN 12207" in std, std
    assert not any("85-210" in v or "20-302" in v for v in std), std  # aliases, index codes


def test_numeric_wordings_with_notes_and_slashed_comparators() -> None:
    reqs = _extract(
        "- Coef. de transmission thermique Uw (fenêtre) <= 1.20 W/m2.°C\n"
        "- Coef. de transmission thermique Ud (portes) <= 1.50 W/m2.°C\n"
        "- Coef. de transmission thermique Ug (vitrage) <= 1.00 W/m2.°C\n"
        "- facteur solaire Sw </= 0.35\n"
        "- performance acoustique minimale : RAtr ≥ 30dB\n"
        "- Les Rw+C tr seront calculés pour un classement des façades de 35 dB."
    )
    assert {1.2, 1.5} <= _numbers(reqs, F.UW)
    assert _numbers(reqs, F.UG) == {1.0}
    assert _numbers(reqs, F.SW) == {0.35}
    assert {30.0, 35.0} <= _numbers(reqs, F.ACOUSTIC)


def test_certification_marks_with_their_scope() -> None:
    reqs = _extract(
        "La certification minimale requise est la certification NF.\n\n"
        "Quincaillerie comportant la marque NF040.\n\n"
        "Label ACOTHERM AC2 ; bois certifié CTB-B+.\n\n"
        "Paumelles renforcées NF SNFQ laquées ; label EWAA et label ECCA.\n\n"
        "Les fiches environnementales (FDES) et les essais CEBTP seront fournis."
    )
    certs = _values(reqs, F.CERTIFICATIONS)
    for want in ("NF", "NF040", "ACOTHERM AC2", "CTB-B+", "NF SNFQ", "EWAA", "ECCA"):
        assert want in certs, (want, certs)
    assert not {"FDES", "CEBTP", "SNFQ", "ACOTHERM"} & certs, certs


def test_coded_values_of_glazing_colour_and_steel() -> None:
    reqs = _extract(
        "Double vitrage isolant 4/16 argon/4 ; ailleurs le vitrage sera du SP510/14/4.\n\n"
        "Profilés de teinte Brun cuivré RAL 8004 ou Brun argile RAL 8003.\n\n"
        "Porte acier de type robuste."
    )
    assert {"4/16 argon/4", "SP510/14/4"} <= _values(reqs, F.GLAZING_COMPOSITION)
    colours = " | ".join(_values(reqs, F.COLOR))
    assert "RAL 8004" in colours and "RAL 8003" in colours, colours
    assert "Acier" in _values(reqs, F.FRAME_MATERIAL)
    choice = _extract("Fenêtre type aluminium, PVC ou bois avec double vitrage.")
    assert {"Aluminium", "PVC", "Bois"} <= _values(choice, F.FRAME_MATERIAL)
    article = _extract("3-08-1 Châssis fixe trapézoïdal avec vitrage feuilleté.")
    assert not _values(article, F.GLAZING_COMPOSITION)


def test_the_steel_a_frame_stands_on_is_not_its_material() -> None:
    reqs = _extract(
        "Ensemble aluminium : toutes les menuiseries de ce chapitre comportent :\n"
        "- cadre d'ossature galvanisé en profilés acier, scellé au gros œuvre ;\n"
        "- des renforts en profilés acier galvanisé dans les montants.",
        heading="5.1.1 Façades vitrées et baies d'accès",
    )
    assert _values(reqs, F.FRAME_MATERIAL) == {"Aluminium"}
    # a steel door still is one, with its frame's stiffeners named after it
    doors = _extract("Portes en acier, profilés acier renforcés aux angles.")
    assert _values(doors, F.FRAME_MATERIAL) == {"Acier"}


def test_hardware_parts_keep_their_qualifiers_to_the_clause_end() -> None:
    reqs = _extract(
        "Quincaillerie :\n\n"
        "- Gâches en Zamak ou en PA 66 chargé de fibres de verre ;\n"
        "- béquille formant butoir au sol et permettant le maintien de la porte ouverte ;\n"
        "- Paumelles en acier bichromaté laqué, de teinte blanche ;\n"
        "- Ferme-porte à glissière intégré au dormant de porte de chez Dorma ou équivalent ;\n"
        "- Gâche électrique suivant tableau de menuiseries."
    )
    hardware = _values(reqs, F.HARDWARE)
    for want in (
        "béquille formant butoir au sol",
        "Paumelles en acier bichromaté laqué",
        "Ferme-porte à glissière intégré au dormant de porte de chez Dorma",
        "Gâche électrique",
    ):
        assert want in hardware, (want, hardware)


def test_items_listed_under_a_shutter_article() -> None:
    reqs = _extract(
        "Les volets seront composés de :\n\n"
        "- tablier composé de lames en aluminium double paroi avec mousse isolante ;\n"
        "- La motorisation électrique avec fins de course ;\n"
        "- verrouillage automatique du volet en position fermée",
        heading="4.2 Volets roulants",
    )
    shutters = " | ".join(_values(reqs, F.SHUTTERS))
    for want in (
        "lames en aluminium double paroi",
        "motorisation électrique",
        "verrouillage automatique",
    ):
        assert want in shutters, (want, shutters)
    store = _extract("Toile acrylique sur store à projection motorisé.")
    assert any("store à projection" in v.lower() for v in _values(store, F.SHUTTERS))


def test_removal_and_no_values_from_document_lists_or_list_titles() -> None:
    reqs = _extract("La dépose des portes et volets roulants existants est due au présent lot.")
    installation = " | ".join(_values(reqs, F.INSTALLATION))
    for want in ("dépose des portes",):
        assert want in installation, (want, installation)
    documents = _extract("Fournir les fiches techniques des serrures, mastics et paumelles.")
    assert not _values(documents, F.HARDWARE)
    # a label on a line the PDF joined starts another statement: its plan lists no glass
    joined = _extract(
        "Châssis fixe vitré en aluminium, double vitrage feuilleté de composition 6/12/4 de type"
        " CLAIR Dimensions approximatives : suivant plan de repérage et DPGF"
    )
    assert any(v.startswith("double vitrage") for v in _values(joined, F.GLAZING_TYPE))
    listed = _extract("Fournir les plans de repérage des châssis à double vitrage 6/12/4.")
    assert not _values(listed, F.GLAZING_TYPE)
    title = _extract("Tablier :\n- lames en aluminium", heading="4.2 Volets roulants")
    assert "Tablier" not in _values(title, F.SHUTTERS)


def test_finish_species_and_coatings_of_the_joinery() -> None:
    reqs = _extract(
        "Bois : mélèze ou eucalyptus lasuré teinte au choix de l'Architecte.\n\n"
        "Finition laquée par poudre polyester thermodurcissable sur une épaisseur de 80 microns, "
        "aspect satiné."
    )
    finish = " | ".join(_values(reqs, F.FINISH))
    for want in ("mélèze", "eucalyptus", "poudre polyester thermodurcissable", "aspect satiné"):
        assert want in finish, (want, finish)
    handle = _extract("Poignées en aluminium anodisé sur les fenêtres.")
    assert not _values(handle, F.FINISH)


def test_profile_makers_glazing_bars_and_traditional_profiles() -> None:
    reqs = _extract(
        "Les ensembles menuisés proviendront de fournisseurs réputés tel que BIEBER, LORILLARD "
        "ou techniquement équivalent.\n\n"
        "Porte isolante simple action (WICSTYLE 65FP ou techniquement équivalent).\n\n"
        "- Petits bois rapportés face interne selon plans.\n\n"
        "Profils traditionnels à mouton et gueule de loup."
    )
    profiles = " | ".join(_values(reqs, F.PROFILE_SYSTEM))
    for want in (
        "BIEBER",
        "LORILLARD",
        "WICSTYLE 65FP",
        "Petits bois rapportés face interne",
        "mouton et gueule de loup",
    ):
        assert want in profiles, (want, profiles)
    # a range's name ends before its colour and the words after it
    named = _values(
        _extract("Châssis GALENE 65 RAL 9016.\n\nPortes WICLINE 75 ou similaire."), F.PROFILE_SYSTEM
    )
    assert {"GALENE 65", "WICLINE 75"} <= named and not {"GALENE 65 RAL", "WICLINE 75 ou"} & named


def test_no_hardware_or_shutter_values_from_general_or_framing_sentences() -> None:
    general = _extract(
        "Les ferrures utilisées seront de bonne qualité.\n\n"
        "Chaque serrure livrée avec 3 clés.\n\n"
        "Le contrôle, le réglage et la remise en état des paumelles et serrures.\n\n"
        "Serrure à plus de 30 cm d'un angle rentrant.\n\n"
        "Fourniture du cylindre des portes provisoires."
    )
    assert not _values(general, F.HARDWARE)
    lock_case = _extract("Crémone encastrée avec coffre de serrure et cylindre simple entrée.")
    assert not any("coffre" in v.lower() for v in _values(lock_case, F.SHUTTERS))
    framing = _extract("Le rajout de volets roulants extérieurs.", heading="1 Objet du marché")
    assert not _values(framing, F.SHUTTERS)
    contents = _extract("3.6 Volets bois extérieurs ........................ 36")
    assert not _values(contents, F.SHUTTERS)


def test_a_contents_page_read_as_articles_requires_nothing() -> None:
    text = (
        "# Sommaire\n\n## 3.1 Fenêtres 4\n\n## 3.2 Volets roulants 6\n\n"
        "Volets roulants électriques 6 Volets roulants manuels 7 Brise-soleil orientables 8\n\n"
        "# 3 Menuiseries extérieures\n\n## 3.1 Fenêtres\n\nFenêtres en bois.\n\n"
        "## 3.2 Volets roulants\n\nVolets roulants à lames en aluminium.\n"
    )
    document, _ = parse_document(text.encode(), "cctp.md")
    shutters = _values(extract_with_rules(chunk_document(document)), F.SHUTTERS)
    assert "Volets roulants à lames en aluminium" in shutters
    assert not any("manuels" in v for v in shutters)


def test_a_contents_page_is_known_by_its_run_of_lines_and_never_holds_sentences() -> None:
    def read(text: str) -> list[Requirement]:
        document, _ = parse_document(text.encode(), "cctp.md")
        return extract_with_rules(chunk_document(document))

    articles = (
        "# 3 Menuiseries extérieures\n\n## 3.1 Fenêtres\n\nFenêtres en bois.\n\n"
        "## 3.2 Volets roulants\n\nVolets roulants à lames en aluminium.\n"
    )
    # entries worded unlike their articles: known by the lines run under them
    contents = (
        "# Sommaire\n\n## 3.1 Fenêtres 4\n\n## 3.2 Volets roulants manuels 6\n\n"
        "Volets roulants à manivelle 6 3.2.1 Coffres 7\n\n## 3.3 Stores intérieurs 8\n\n"
    )
    shutters = _values(read(contents + articles), F.SHUTTERS)
    assert "Volets roulants à lames en aluminium" in shutters
    assert not any("manivelle" in v or "Stores" in v for v in shutters)
    # the text after the last contents line, in sentences, is read
    preamble = "# Sommaire\n\n## 3.1 Fenêtres 4\n\nLes châssis seront en PVC. Pose en applique.\n\n"
    assert "PVC" in _values(read(preamble + articles), F.FRAME_MATERIAL)


def test_part_descriptions_keep_counts_and_whole_names() -> None:
    reqs = _extract(
        "Ferrage 4 paumelles de 160 mm par vantail.\n\n"
        "Crémone-serrure à verrouillage automatique, demi-cylindre européen et serrures.\n\n"
        "Barre anti-panique de type 42 CLASSIC de chez Dupont."
    )
    hardware = _values(reqs, F.HARDWARE)
    joined = " | ".join(hardware)
    for want in (
        "4 paumelles de 160 mm",
        "demi-cylindre européen",
        "Barre anti-panique de type 42",
    ):
        assert want in joined, (want, joined)
    assert not any(v.startswith(("serrure à verrouillage", "cylindre")) for v in hardware)
    assert "serrures" not in hardware  # a bare name beside described parts


def test_installation_reads_how_the_frame_is_sealed_and_fixed() -> None:
    reqs = _extract(
        "Le calfeutrement entre dormant et maçonnerie sera réalisé par mastic élastomère "
        "sur fond de joint.\n\n"
        "Étanchéité à l\u2019air assurée par une bande pré-comprimée en périphérie du dormant.\n\n"
        "Bavette aluminium laquée en partie basse des fenêtres.\n\n"
        "Les châssis seront posés dans les feuillures existantes.\n\n"
        "Fixation par pattes galvanisées et chevilles inox dans la maçonnerie.\n\n"
        "Dépose de toutes les menuiseries extérieures existantes et évacuation en décharge."
    )
    joined = " | ".join(_values(reqs, F.INSTALLATION))
    for want in (
        "mastic élastomère sur fond de joint",
        "bande pré-comprimée",
        "Bavette aluminium",
        "feuillures existantes",
        "pattes galvanisées",
        "Dépose de toutes les menuiseries extérieures existantes",
    ):
        assert want in joined, (want, joined)


def test_a_seal_or_a_fixing_needs_its_product_or_method() -> None:
    def installation(body: str) -> set[str]:
        return _values(_extract(body), F.INSTALLATION)

    # named alone, a seal or a fixing is what every frame has
    for body in (
        "Calfeutrement périphérique entre dormant et maçonnerie.",
        "Joints d'étanchéité entre dormant et gros œuvre.",
        "Fixation mécanique des dormants dans la maçonnerie.",
        "Pattes de fixation fournies avec les dormants.",
        "Fixation par pattes sur les tableaux.",
    ):
        assert not installation(body), body
    # what it is made of or how it holds makes it a requirement
    assert installation("Joints d'étanchéité entre dormant et gros œuvre en mastic élastomère.")
    assert installation("Fixation mécanique par chevilles à expansion dans la maçonnerie.")
    assert installation("Pattes de fixation en acier galvanisé tous les 60 cm sur les dormants.")


def test_installation_skips_glazing_roofing_and_hardware_wording() -> None:
    reqs = _extract(
        "Les vitrages seront posés sur joint silicone en périphérie des parcloses.\n\n"
        "La membrane d'étanchéité de la toiture terrasse sera relevée en acrotère.\n\n"
        "Fixation par vis des paumelles sur le dormant."
    )
    assert not _values(reqs, F.INSTALLATION)


def test_installation_reads_a_clause_once() -> None:
    reqs = _extract("Les menuiseries seront posées sur précadres bois traités classe 3.")
    assert _values(reqs, F.INSTALLATION) == {"posées sur précadres bois traités classe 3"}


def test_installation_skips_weatherstrips_price_scope_and_bans() -> None:
    reqs = _extract(
        "Joints EPDM co-extrudés entre ouvrant et dormant, joint de frappe périphérique.\n\n"
        "Bavettes et tablettes d'appui compris dans le prix des menuiseries.\n\n"
        "Précadres si nécessaire.\n\n"
        "L'emploi de mousse polyuréthanne expansive est interdit pour le calfeutrement."
    )
    assert not _values(reqs, F.INSTALLATION)


def test_installation_reads_spelling_variants_and_trims() -> None:
    reqs = _extract(
        "Fixation par pates à scellement dans la maçonnerie.\n\n"
        "Couvre-joints en aluminium laqué de 40 mm sur la périphérie intérieure.\n\n"
        "Menuiseries posées en tableau adaptées à l'isolation par l'extérieur de 140 mm."
    )
    joined = " | ".join(_values(reqs, F.INSTALLATION))
    for want in ("pates à scellement", "Couvre-joints en aluminium", "isolation par l'extérieur"):
        assert want in joined, (want, joined)
    assert not any(v.startswith("joints") for v in _values(reqs, F.INSTALLATION))


def test_installation_reads_sealing_joints_foam_and_the_sealant_s_class() -> None:
    reqs = [
        *_extract(
            "Les joints d'étanchéité entre dormants et maçonnerie seront réalisés au mastic.\n\n"
            "Remplissage du jeu périphérique par mousse de polyuréthane expansive."
        ),
        *_extract("Joint MS polymère en périphérie des dormants."),
    ]
    joined = " | ".join(_values(reqs, F.INSTALLATION))
    for want in ("joints d'étanchéité", "mousse de polyuréthane", "Joint MS polymère"):
        assert want in joined, (want, joined)
    # the bead's own sentence names no frame: its heading says what it seals
    bead = _extract(
        "Finition par cordon de mastic acrylique de première catégorie.", "4.3 Calfeutrement"
    )
    assert any("cordon de mastic" in v for v in _values(bead, F.INSTALLATION))
    glazing = _extract(
        "Mastic silicone de première catégorie entre vitrage et parclose.", "4.3 Calfeutrement"
    )
    assert not _values(glazing, F.INSTALLATION)
    gaskets = _extract("Les joints d'étanchéité des ouvrants seront en EPDM.", "4.3 Menuiseries")
    assert not _values(gaskets, F.INSTALLATION)
    # a lead-in to a sentence is no value; a spec after a colon is
    lead = _extract(
        "Joints d'étanchéité : Les produits du calfeutrement des dormants seront neufs."
    )
    assert not _values(lead, F.INSTALLATION)
    spec = _extract("Joints d'étanchéité : mastic élastomère sur fond de joint, en périphérie.")
    assert _values(spec, F.INSTALLATION) == {
        "Joints d'étanchéité : mastic élastomère sur fond de joint"
    }


def test_installation_keeps_the_value_that_names_a_material() -> None:
    reqs = _extract(
        "Bavettes prévues sur toutes les baies du rez-de-chaussée et des étages.\n\n"
        "Bavettes aluminium 15/10.\n\n"
        "Tous les couvre-joints et habillages nécessaires."
    )
    assert _values(reqs, F.INSTALLATION) == {"Bavettes aluminium 15/10"}


@pytest.mark.parametrize(
    ("sentence", "want"),
    [
        ("Chaque ouvrant recevra un entrebâilleur à blocage.", "entrebâilleur à blocage"),
        (
            "Chaque ouvrant recevra un dispositif anti-fausse manœuvre.",
            "dispositif anti-fausse manœuvre",
        ),
        ("Ferrure oscillo-battante invisible.", "Ferrure oscillo-battante invisible"),
        ("Demi-cylindre côté rue et bouton moleté côté local.", "bouton moleté côté local"),
        ("Fermeture par 4 points de verrouillage.", "4 points de verrouillage"),
        (
            "Serrure de sûreté, 4 points de verrouillage.",
            "Serrure de sûreté, 4 points de verrouillage",
        ),
        ("Sélecteur de fermeture pour les portes à deux vantaux.", "Sélecteur de fermeture"),
        ("Ouverture depuis la rue par carré pompier.", "carré pompier"),
        ("Joint anti-pince-doigts côté paumelles.", "Joint anti-pince-doigts côté paumelles"),
        ("Double béquillage en aluminium.", "Double béquillage en aluminium"),
        ("Bras de compas à frein réglable.", "Bras de compas à frein réglable"),
        ("Fiches à platine laquées blanc.", "Fiches à platine laquées blanc"),
        (
            "Ferme-porte à crémaillère avec bras à compas.",
            "Ferme-porte à crémaillère avec bras à compas",
        ),
        (
            "Crémone à larder avec coffre de serrure laqué et demi-cylindre.",
            "Crémone à larder avec coffre de serrure laqué",
        ),
        ("Paumelles en inox ou aluminium anodisé.", "Paumelles en inox ou aluminium anodisé"),
        ("Crémone pompier avec poignée laquée.", "Crémone pompier"),
        ("-serrure de sûreté à trois points", "serrure de sûreté à trois points"),
    ],
)
def test_hardware_parts_named_by_their_function_component_or_material(
    sentence: str, want: str
) -> None:
    assert want in _values(_extract(sentence), F.HARDWARE)


def test_a_part_read_inside_another_is_read_once() -> None:
    box = _values(_extract("Boîtier de crémone à verrouillage central."), F.HARDWARE)
    assert box == {"Boîtier de crémone à verrouillage central"}, box
    lock = _values(_extract("Crémone à larder avec coffre de serrure laqué."), F.HARDWARE)
    assert lock == {"Crémone à larder avec coffre de serrure laqué"}, lock
    screws = _values(
        _extract("Les pattes seront posées en vis-à-vis des montants inox."), F.HARDWARE
    )
    assert not screws, screws


def test_no_hardware_from_general_statements_or_other_doors() -> None:
    reqs = _extract(
        "Les ferrures seront dissimulées dans la feuillure.\n\n"
        "Les ferme-portes devront rester accessibles pour le réglage.\n\n"
        "Les portes des WC recevront une serrure à voyant.\n\n"
        "A charge du lot électricité : les gâches électriques.\n\n"
        "Les paumelles auront une force adaptée au poids des vantaux.\n\n"
        "Les crémones assureront une fermeture sans jeu."
    )
    assert not _values(reqs, F.HARDWARE), _values(reqs, F.HARDWARE)
    # fittings in general, named alone, are no part
    assert not _values(_extract("Fourniture et pose des ferrures et accessoires."), F.HARDWARE)
    kept = _extract("Les poignées seront de type béquille.")
    assert _values(kept, F.HARDWARE) == {"poignées seront de type béquille"}


def test_a_product_named_or_similar_is_read_like_one_named_or_equivalent() -> None:
    shutters = _values(
        _extract("Volets roulants à moteur filaire, moteur type Kelvo 20 ou similaire."), F.SHUTTERS
    )
    assert any("Kelvo 20" in v for v in shutters), shutters
    profiles = _values(
        _extract("Menuiseries en profilés de type gamme Ardenne 70 ou similaire."),
        F.PROFILE_SYSTEM,
    )
    assert any("Ardenne 70" in v for v in profiles), profiles


def test_two_parts_of_one_name_in_an_article_are_both_read() -> None:
    reqs = _extract(
        "- Poignées de tirage en inox brossé\n"
        "- Poignées de manœuvre laquées blanc\n"
        "- Poignées\n"
        "- Paumelles à billes de 110 mm\n"
        "- Paumelles réglables en trois dimensions"
    )
    hardware = _values(reqs, F.HARDWARE)
    assert hardware == {
        "Poignées de tirage en inox brossé",
        "Poignées de manœuvre laquées blanc",
        "Paumelles à billes de 110 mm",
        "Paumelles réglables en trois dimensions",
    }, hardware


@pytest.mark.parametrize(
    ("sentence", "heading", "want"),
    [
        (
            "Le titulaire assure la réservation et la pose d'entrées d'air sur les châssis.",
            None,
            set(),  # the inlets with no kind say nothing to price apart
        ),
        (
            "Pose d'entrées d'air hygroréglables acoustiques sur les fenêtres, "
            "type Ventilo 3 ou similaire.",
            None,
            {"entrées d'air hygroréglables acoustiques", "type Ventilo 3 ou similaire"},
        ),
        (
            "Débit 15 m3/h, 30 m3/h et 45 m3/h suivant pièces.",
            "4.2 Entrées d'air",
            {"15 m3/h, 30 m3/h et 45 m3/h"},
        ),
        (
            "Les mortaises seront réalisées en atelier.",
            "4.3 Pose des entrées d'air acoustiques",
            {"entrées d'air acoustiques"},
        ),
        (
            "Découpe et mise en place des grilles de ventilation autoréglables du lot CVC.",
            None,
            {"grilles de ventilation autoréglables"},
        ),
    ],
)
def test_air_inlets_the_lot_supplies_fits_or_slots_for(
    sentence: str, heading: str | None, want: set[str]
) -> None:
    reqs = _extract(sentence, heading=heading) if heading else _extract(sentence)
    assert _values(reqs, F.AIR_INLETS) == want


def test_no_air_inlet_from_a_box_without_one_or_a_facade_rating() -> None:
    reqs = _extract(
        "Coffres de volets roulants posés sans entrée d'air.\n\n"
        "Isolement de façade DnT,A,tr = 35 dB, menuiserie et entrées d'air comprises."
    )
    assert not _values(reqs, F.AIR_INLETS), _values(reqs, F.AIR_INLETS)


@pytest.mark.parametrize(
    ("sentence", "heading", "want"),
    [
        (
            "Caisson isolé R=1,8 m²K/W, manœuvre manuelle par treuil, coulisses en aluminium laqué.",
            "3.4 Volets roulants",
            {
                "Caisson isolé R=1,8 m2K/W",
                "manœuvre manuelle par treuil",
                "coulisses en aluminium laqué",
            },
        ),
        (
            "Mécanisme d'enroulement par moteur filaire 230 V, compris raccordement sur attente.",
            "3.4 Volets roulants",
            {"moteur filaire 230 V"},
        ),
        (
            "Les stores seront équipés d'un anémomètre et d'un luxmètre.",
            "5.2 Protections solaires",
            {"anémomètre", "luxmètre"},
        ),
        (
            "Pilotage par commande centralisée et télécommande radio individuelle.",
            "5.2 Protections solaires",
            {"commande centralisée", "télécommande radio individuelle"},
        ),
        (
            "Brise-soleil à lames fixes de chez ACME type HELIOS 80 ou techniquement équivalent.",
            "5.3 Protections solaires",
            {"Brise-soleil à lames fixes", "type HELIOS 80 ou techniquement équivalent"},
        ),
        (
            "Fourniture de stores vénitiens de chez ACME modèle ORION.",
            "5.4 Stores intérieurs",
            {"ACME", "ORION"},
        ),
        (
            "Les volets seront posés sur gonds et pentures à l'ancienne.",
            "5.5 Volets en bois",
            {"gonds", "pentures"},
        ),
        (
            "Mise en œuvre d'un système anti-soulèvement.",
            "3.4 Volets roulants",
            {"système anti-soulèvement"},
        ),
        ("Secours par manivelle amovible.", "3.4 Volets roulants", {"manivelle amovible"}),
        ("Coefficient du caisson Uc ≤ 0,9 W/m².K.", "3.4 Volets roulants", {"Uc ≤ 0,9 W/m2.K"}),
    ],
)
def test_shutter_parts_drive_controls_and_models(
    sentence: str, heading: str, want: set[str]
) -> None:
    assert want <= _values(_extract(sentence, heading=heading), F.SHUTTERS)


def test_a_shutter_is_read_from_its_article_heading() -> None:
    reqs = _extract("Fourniture et pose sur mesure.", heading="6.1 Stores bannes motorisés")
    assert _values(reqs, F.SHUTTERS) == {"Stores bannes motorisés"}


def test_the_heading_names_the_shutter_only_when_the_body_does_not() -> None:
    reqs = _extract("Stores vénitiens en aluminium.", heading="6.2 Stores intérieurs")
    assert _values(reqs, F.SHUTTERS) == {"Stores vénitiens en aluminium"}


def test_a_long_article_s_next_part_has_no_heading_to_read() -> None:
    filler = "Texte de remplissage sans objet. " * 75
    reqs = _extract(f"{filler}\n\nStores du hall selon le plan de façade.", heading="6.3 Divers")
    assert not _values(reqs, F.SHUTTERS), _values(reqs, F.SHUTTERS)


def test_no_shutter_part_outside_a_shutter_article() -> None:
    reqs = _extract(
        "Les coulisses de la porte de garage sont exclues.\n\n"
        "Moteur de la porte automatique hors lot.\n\n"
        "Commande centralisée de l'éclairage."
    )
    assert not _values(reqs, F.SHUTTERS), _values(reqs, F.SHUTTERS)


@pytest.mark.parametrize(
    ("sentence", "want"),
    [
        ("Ensemble avec ouvrant à la française et imposte fixe.", {"imposte fixe"}),
        ("Châssis de désenfumage à commande pneumatique.", {"Châssis de désenfumage"}),
        (
            "Accès au hall par portes coulissantes automatiques.",
            {"portes coulissantes automatiques"},
        ),
        ("Châssis vitré fixe en partie haute.", {"Châssis vitré fixe"}),
        ("Fenêtre tiercée pour la chambre.", {"Fenêtre tiercée"}),
        ("Parties ouvrantes à soufflet en partie haute.", {"Parties ouvrantes à soufflet"}),
        ("Ouvrant à l'anglaise pour la cuisine.", {"Ouvrant à l'anglaise"}),
        ("Vantail rabattable pour le nettoyage.", {"Vantail rabattable"}),
        ("Ouvrants cachés pour les grandes baies.", {"Ouvrants cachés"}),
        ("Porte simple action à fermeture automatique.", {"Porte simple action"}),
        ("Bloc-porte à double action vers la cuisine.", {"à double action"}),
        ("CHASSIS FIXE TRAPEZOIDAL EN PIGNON.", {"CHASSIS FIXE TRAPEZOIDAL"}),
        ("Châssis fixe de forme pentagonale en pignon.", {"Châssis fixe de forme pentagonale"}),
        ("Baie à 3 vantaux coulissants.", {"3 vantaux coulissants"}),
        ("Châssis composé d'un fixe et d'un ouvrant.", {"Châssis composé"}),
    ],
)
def test_opening_types_an_estimator_prices_apart(sentence: str, want: set[str]) -> None:
    assert want <= _values(_extract(sentence), F.OPENING_TYPE)


def test_two_openings_of_one_frame_word_in_an_article_are_both_read() -> None:
    reqs = _extract("Châssis fixe en partie basse, châssis de désenfumage en partie haute.")
    assert {"Châssis fixe", "châssis de désenfumage"} <= _values(reqs, F.OPENING_TYPE)


def test_no_opening_type_from_a_tilting_handle_or_a_sliding_bracket() -> None:
    reqs = _extract(
        "Poignée basculante sur les ouvrants.\n\nAttaches coulissantes pour la dilatation.\n\n"
        "Façade en mur-rideau à grille."  # a facade system, kept as a profile system
    )
    assert not _values(reqs, F.OPENING_TYPE), _values(reqs, F.OPENING_TYPE)


@pytest.mark.parametrize(
    ("sentence", "heading", "want"),
    [
        (
            "Vitrage feuilleté sur les 2 faces en rez-de-chaussée.",
            None,
            "feuilleté sur les 2 faces",
        ),
        ("Vitrage feuilleté aux deux faces pour les portes.", None, "feuilleté aux deux faces"),
        ("Double vitrage avec 1 face feuilletée côté rue.", None, "1 face feuilletée"),
        ("Double vitrage 2 faces feuilletées.", None, "2 faces feuilletées"),
        ("VITRAGE FEUILLETE DE SECURITE EN ALLEGE.", None, "VITRAGE FEUILLETE DE SECURITE"),
        ("Porte vitrée avec vitrage STADIP 44.2 en partie basse.", None, "STADIP 44.2"),
        ("Vitrage feuilleté 44/2 en allège.", None, "44/2"),
        ("Allèges : 66.2 ; portes : 44.2.", "4.2 Vitrages de sécurité", "66.2"),
        ("Classement 1(B)1 selon la norme NF EN 12600.", None, "1B1"),
    ],
)
def test_laminated_glass_by_faces_make_up_and_class(
    sentence: str, heading: str | None, want: str
) -> None:
    reqs = _extract(sentence, heading=heading) if heading else _extract(sentence)
    found = _values(reqs, F.SAFETY_GLAZING)
    assert any(want in v for v in found), found


def test_glazing_bars_between_the_panes_are_no_spacer() -> None:
    reqs = _extract("Double vitrage avec petits bois intercalaires en laiton.")
    assert not _values(reqs, F.SPACER), _values(reqs, F.SPACER)
    reqs = _extract("Double vitrage à intercalaire warm-edge noir.")
    assert _values(reqs, F.SPACER)


@pytest.mark.parametrize(
    "sentence",
    [
        "Porte de service sans serrure, fermée par l'intérieur.",
        "Pas de poignée côté extérieur (ouverture depuis l'accueil).",
        "Aucune serrure sur les châssis fixes.",
        "Toile tendue sur bras articulés pour les stores bannes.",
        "Crochets de sécurité fixés à la charpente par vis inox.",
    ],
)
def test_no_hardware_named_as_missing_or_on_a_blind_or_a_roof(sentence: str) -> None:
    reqs = _extract(sentence)
    assert not _values(reqs, F.HARDWARE), _values(reqs, F.HARDWARE)


def test_parts_listed_under_a_removal_are_none_to_supply() -> None:
    def hardware(body: str) -> set[str]:
        return _values(_extract(body), F.HARDWARE)

    assert not hardware("Dépose des accessoires : poignées, crémones, fixations.")
    assert not hardware("Démontage des équipements existants :\n- poignées\n- crémones\n")
    # a supply after its removal is still one
    assert hardware("Fourniture et pose, après dépose des anciens châssis : crémone inox.")


def test_an_automatic_door_s_equipment_is_hardware() -> None:
    reqs = _extract(
        "Opérateur électromécanique encastré. Deux radars de détection, sélecteur de"
        " programmes à clé et batterie de secours.",
        "2.4 Porte coulissante automatique",
    )
    assert _values(reqs, F.HARDWARE) >= {
        "Opérateur électromécanique encastré",
        "radars de détection",
        "sélecteur de programmes à clé",
        "batterie de secours",
    }
    # a shutter's motor, or a door that is not automatic, is not
    assert not _values(_extract("Volets roulants à moteur, commande automatique."), F.HARDWARE)
    assert not _values(_extract("Porte d'entrée avec détecteur de fumée."), F.HARDWARE)


def test_a_handle_named_as_missing_is_no_handle() -> None:
    reqs = _extract("Verrou haut. Vantail de service non muni de poignée côté couloir.")
    assert not any(v.lower().startswith("poign") for v in _values(reqs, F.HARDWARE))


def test_a_part_ends_at_a_closing_bracket_and_keeps_a_note_in_brackets() -> None:
    reqs = _extract(
        "Fermeture par crémone (2 points) et serrure à larder.\n\n"
        "Équipement des portes (poignées longues) et tirants."
    )
    found = _values(reqs, F.HARDWARE)
    assert "crémone (2 points)" in found, found
    assert "poignées longues" in found, found


def test_a_named_product_keeps_the_part_it_is() -> None:
    reqs = _extract("Serrure à larder type ZX40 de chez Acme ou équivalent.")
    assert _values(reqs, F.HARDWARE) == {"Serrure à larder type ZX40 de chez Acme ou équivalent"}


@pytest.mark.parametrize(
    ("sentence", "heading"),
    [
        ("Dépose et repose des stores existants.", "5.1 Stores"),
        ("Moteurs raccordés sur l'attente électrique du lot électricité.", "3.4 Volets roulants"),
        ("Guidage par des coulisses latérales assurant le maintien.", "3.4 Volets roulants"),
        ("Fourniture et pose.", "5.6 BRISE-SOLEIL, COMPRIS MOTORISATION"),
        ("Fourniture et pose.", "5.7 STORES"),
        ("Rideau métallique 4200 x 3100 mm Ens 1 Total rideau métallique.", "6.1 Fermetures"),
    ],
)
def test_no_vague_shutter_part_heading_or_priced_line(sentence: str, heading: str) -> None:
    found = _values(_extract(sentence, heading=heading), F.SHUTTERS)
    vague = {v for v in found if v.lower() in {"moteurs", "stores existants", "brise-soleil"}}
    assert not vague and not any(
        "assurant" in v or "Total" in v or "existant" in v or "COMPRIS" in v for v in found
    ), found


def test_a_drive_word_inside_a_longer_shutter_value_is_read_once() -> None:
    reqs = _extract(
        "Volets roulants à manœuvre électrique filaire avec interrupteur.",
        heading="3.4 Volets roulants",
    )
    found = _values(reqs, F.SHUTTERS)
    assert "filaire" not in found, found


def test_tempering_is_no_tempered_glass_but_capitals_are_read() -> None:
    reqs = _extract("Les verres exposés au soleil recevront une trempe contre la casse thermique.")
    assert not _values(reqs, F.SAFETY_GLAZING), _values(reqs, F.SAFETY_GLAZING)
    assert "VITRAGE TREMPE" in _values(
        _extract("VITRAGE TREMPE EN PARTIE BASSE."), F.SAFETY_GLAZING
    )


def test_a_make_up_inside_a_laminated_glass_value_is_read_once() -> None:
    reqs = _extract("Vitrage feuilleté de sécurité 44.2 en allège.")
    assert _values(reqs, F.SAFETY_GLAZING) == {"Vitrage feuilleté de sécurité 44.2"}


@pytest.mark.parametrize(
    ("sentence", "heading", "want"),
    [
        (
            "Stores vénitiens en aluminium de 25 mm - Pose en tableau.",
            "4.2 Stores",
            "Stores vénitiens en aluminium de 25 mm",
        ),
        (
            "Les persiennes coulissantes en aluminium seront posées en applique.",
            "4.3 Persiennes",
            "persiennes coulissantes en aluminium",
        ),
        (
            "Volets battants en bois massif - Ferrage par pentures.",
            "4.4 Volets battants",
            "Volets battants en bois massif",
        ),
        (
            "Stores intérieurs occultants 1200 x 1500 Ens 4",
            "4.2 Stores",
            "Stores intérieurs occultants",
        ),
    ],
)
def test_a_shutter_is_read_up_to_its_verb_a_dash_or_its_sizes(
    sentence: str, heading: str, want: str
) -> None:
    found = _values(_extract(sentence, heading=heading), F.SHUTTERS)
    assert want in found, found
    assert not any(" - " in v or "seront" in v or "1200" in v for v in found), found


def test_slats_are_read_by_their_kind() -> None:
    reqs = _extract("Les stores extérieurs ont des lames perforées de 60 mm.", heading="4.2 Stores")
    assert "lames perforées de 60 mm" in _values(reqs, F.SHUTTERS)


def test_a_part_removed_or_put_back_is_not_supplied() -> None:
    reqs = _extract(
        "Dépose / repose des stores vénitiens pendant les travaux.", heading="4.2 Stores"
    )
    assert _values(reqs, F.SHUTTERS) == set()
    reqs = _extract("Dépose des crémones à levier et pose de crémones neuves à clé.")
    assert _values(reqs, F.HARDWARE) == {"crémones neuves à clé"}


def test_no_bare_radio_and_no_size_as_a_heading_kind() -> None:
    reqs = _extract("Volets roulants à commande radio.", heading="4.1 Volets roulants")
    assert "radio" not in _values(reqs, F.SHUTTERS)
    reqs = _extract("Fourniture et pose.", heading="4.6 Stores 1200 x 1500")
    assert _values(reqs, F.SHUTTERS) == set()


@pytest.mark.parametrize(
    ("text", "colour"),
    [  # as the text words it, from its colour word
        (
            "Les profilés seront de teinte RAL au choix de l'architecte.",
            "teinte RAL au choix de l'architecte",
        ),
        ("Couleur RAL suivant choix de l’architecte.", "Couleur RAL suivant choix de l'architecte"),
        (
            "Teinte RAL et aspect au choix de l'architecte.",
            "Teinte RAL et aspect au choix de l'architecte",
        ),
        (
            "Coloris des lames au choix de l'architecte dans la gamme standard du fabricant.",
            "Coloris des lames au choix de l'architecte dans la gamme standard du fabricant",
        ),
        ("Coloris au choix du maître d'œuvre.", "Coloris au choix du maître d'œuvre"),
        (
            "Teinte RAL ou autres selon le choix de l'architecte.",
            "Teinte RAL ou autres selon le choix de l'architecte",
        ),
        # who it is left to, and how a tender may spell it
        (
            "Teinte RAL au choix de l'architecte conseil.",
            "Teinte RAL au choix de l'architecte conseil",
        ),
        (
            "Menuiseries laquées, teintes aux choix de l'architecte.",
            "teintes aux choix de l'architecte",
        ),
        (
            "Teinte RAL, coloris au choix du maître d'œuvre.",
            "Teinte RAL, coloris au choix du maître d'œuvre",
        ),
        # a colour named before it is another part's
        (
            "Teinte grise pour les châssis, coloris des volets au choix de l'architecte.",
            "coloris des volets au choix de l'architecte",
        ),
    ],
)
def test_a_colour_left_to_the_architect_is_a_colour(text: str, colour: str) -> None:
    assert colour in _values(_extract(text), F.COLOR)
    assert not {v for v in _values(_extract(text), F.COLOR) if "choix" in v} - {colour}


def test_a_colour_choice_said_again_keeps_its_first_words() -> None:
    def colour(body: str) -> set[str]:
        return _values(_extract(body), F.COLOR)

    # said again in other words, the first wording stays; a fuller one wins over a vaguer one
    assert colour(
        "Teinte RAL au choix de l'architecte. Panneaux pleins en teintes RAL au choix de "
        "l'architecte."
    ) == {"Teinte RAL au choix de l'architecte"}
    assert colour(
        "Coloris au choix de l'architecte. Profilés de teinte RAL au choix de l'architecte."
    ) == {"teinte RAL au choix de l'architecte"}
    # the range it is chosen in
    assert colour("Teinte RAL au choix de l'architecte dans toute la gamme du fabricant.") == {
        "Teinte RAL au choix de l'architecte dans toute la gamme du fabricant"
    }
    assert colour("Couleur au choix du maître d'œuvre dans le nuancier RAL.") == {
        "Couleur au choix du maître d'œuvre dans le nuancier RAL"
    }
    # another range leaves the chooser the same: one choice, in its first words
    assert colour(
        "Coloris RAL au choix de l'architecte dans le nuancier du gammiste. Habillages en "
        "teinte au choix de l'architecte dans la gamme standard."
    ) == {"Coloris RAL au choix de l'architecte dans le nuancier du gammiste"}


def test_a_colour_left_to_the_architect_is_not_a_part_colour() -> None:
    assert not _values(_extract("Teinte des poignées au choix de l'architecte."), F.COLOR)


@pytest.mark.parametrize(
    "text",
    [
        "Paumelles en laiton, de teinte noire.",
        "Béquilles et crémones de teinte blanche.",
        "Charnières inox, teinte gris anthracite.",
    ],
)
def test_the_colour_of_the_hardware_is_not_the_frame_s(text: str) -> None:
    assert not _values(_extract(text), F.COLOR)
    assert _values(_extract("Les menuiseries seront de teinte blanche."), F.COLOR)


def test_a_paint_s_colour_is_the_frame_s() -> None:
    painted = _extract("Les châssis recevront deux couches de peinture blanche satinée.")
    assert _values(painted, F.COLOR) == {"peinture blanche"}
    assert not _values(_extract("Peinture noire des paumelles."), F.COLOR)


def test_a_door_s_leaves_are_its_opening_type() -> None:
    def leaves(body: str) -> set[str]:
        return {v for v in _values(_extract(body), F.OPENING_TYPE) if "vanta" in v}

    assert leaves("Porte vitrée à deux vantaux égaux, serrure trois points.") == {
        "Porte vitrée à deux vantaux égaux"
    }
    assert leaves("Bloc-porte pleine à un vantail, âme isolante.") == {
        "Bloc-porte pleine à un vantail"
    }
    assert leaves("Porte de service double vantail en acier.") == {
        "Porte de service double vantail"
    }
    assert leaves("Châssis à deux vantaux inégaux.") == {"deux vantaux inégaux"}
    assert leaves("Porte de la réserve vitrée à un vantail.") == {
        "Porte de la réserve vitrée à un vantail"
    }
    # a title run on into its first sentence: the sentence's door
    assert leaves("Portes du hall Porte à deux vantaux.") == {"Porte à deux vantaux"}
    # a door item's title says its leaves
    titled = _extract("Serrure trois points.", heading="2.4 Bloc-porte du hall à double vantail")
    assert {v for v in _values(titled, F.OPENING_TYPE) if "vanta" in v} == {
        "Bloc-porte du hall à double vantail"
    }
    # a part fitted to such doors, a shutter's leaves, a scope or a removal name no opening
    for body in (
        "Ferme-porte à bras pour porte à deux vantaux.",
        "Sélecteur de fermeture sur les portes à double vantail.",
        "Une crémone pompier équipera les portes à deux vantaux.",
        "Volets battants en bois à deux vantaux.",
        "Dépose des portes existantes à deux vantaux.",
    ):
        assert not leaves(body), body


def test_what_the_contractor_may_choose_is_no_opening_type() -> None:
    chosen = _extract("Selon les baies, on pourra réaliser des châssis composés.")
    assert not _values(chosen, F.OPENING_TYPE)
    assert _values(_extract("Les baies seront des châssis composés."), F.OPENING_TYPE)


def test_fixed_parts_are_read_by_where_they_sit() -> None:
    reqs = _extract("Châssis à la française avec fixe en allège et fixes latéraux.")
    assert _values(reqs, F.OPENING_TYPE) == {"à la française", "fixe en allège", "fixes latéraux"}
    assert "Allège vitrée fixe" in _values(_extract("Allège vitrée fixe."), F.OPENING_TYPE)


def test_a_blind_s_arms_are_no_window_hardware() -> None:
    blind = _extract(
        "Bras articulés en aluminium laqué, toile acrylique.", "2.5 Store de la terrasse"
    )
    assert not _values(blind, F.HARDWARE)
    window = _extract("Bras articulés à compas de sécurité.", "2.5 Fenêtres à soufflet")
    assert _values(window, F.HARDWARE) == {"Bras articulés à compas de sécurité"}


def test_accessibility_reads_force_marking_and_threshold_profiles() -> None:
    def access(body: str) -> set[str]:
        return _values(_extract(body), F.ACCESSIBILITY)

    assert access("Ferme-porte réglé, force de fermeture limitée à 50 N.") == {
        "force de fermeture limitée à 50 N"
    }
    assert access("Les portes vitrées recevront des bandes de repérage contrastées.") == {
        "bandes de repérage contrastées"
    }
    assert access("Vitrophanie sur les portes vitrées, à hauteur de vue.") == {
        "Vitrophanie sur les portes vitrées, à hauteur de vue"
    }
    assert access("Profilé de seuil plat en aluminium, ressaut de 2 cm au plus.") == {
        "Profilé de seuil plat en aluminium"
    }
    assert access("Poignées placées à 1,10 ml du sol fini.") == {
        "Poignées placées à 1,10 ml du sol fini"
    }
    # "PMR" opens a value only with a figure after it, and a guard rail's height is none
    assert (
        access("Ensemble conforme à la réglementation PMR en vigueur pour les escaliers.") == set()
    )
    assert access("Porte d'entrée PMR, passage utile de 0,90 m.") == {
        "PMR, passage utile de 0,90 m"
    }
    assert access("Hauteur des garde-corps de terrasse : 1,10 m.") == set()
    assert access("Hauteur de la protection vitrée : 1.10 m.") == set()
    assert access("La force de manipulation des ouvrants restera sous 30 N.") == {
        "force de manipulation des ouvrants restera sous 30 N"
    }
    # a decimal point does not end the value
    assert access("Repérage visuel des portes vitrées par deux bandes à 1.10 m et 1.60 m.") == {
        "Repérage visuel des portes vitrées par deux bandes à 1.10 m et 1.60 m"
    }
    assert access("Seuil plat de 2,5 cm de ressaut au plus.") == {
        "Seuil plat de 2,5 cm de ressaut au plus"
    }
    assert not access("Paumelles, effort d'arrachement de 80 daN.")


def test_a_parts_material_is_not_the_frames_nor_the_finish() -> None:
    text = "Porte du bureau : ferme-porte à bras en aluminium, seuil en aluminium anodisé."
    assert not _values(_extract(text), F.FRAME_MATERIAL)
    assert not _values(_extract(text), F.FINISH)
    assert _values(_extract("Porte du bureau en aluminium anodisé."), F.FINISH)


@pytest.mark.parametrize(
    "body",
    [
        "Portes du local : fermes-portes à glissière en aluminium.",
        "Portes en chêne massif.\n- Profilé de seuil plat, hauteur réduite pour fauteuil, en "
        "aluminium anodisé à rupture de pont thermique.",
    ],
)
def test_a_part_far_from_its_material_keeps_it(body: str) -> None:
    reqs = _extract(body)
    assert not _values(reqs, F.FRAME_MATERIAL) - {"Bois"}
    assert not _values(reqs, F.FINISH) - {"chêne"}
    assert not _values(reqs, F.PROFILE_SYSTEM)


def test_the_joinery_named_after_its_part_keeps_its_material() -> None:
    body = "Fenêtres du séjour.\n- Seuils intégrés aux menuiseries en aluminium."
    assert _values(_extract(body), F.FRAME_MATERIAL) == {"Aluminium"}


@pytest.mark.parametrize(
    ("body", "value"),
    [
        (  # a blind's kind runs on to its model, which ends it
            "Stores vénitiens incorporés au vitrage isolant de 28 mm de type Lamisol ALU sur "
            "toutes les baies du séjour.",
            "Stores vénitiens incorporés au vitrage isolant de 28 mm de type Lamisol ALU",
        ),
        (  # the guides are named first, and a thickness is not cut in its fraction
            "Les coulisses pour volets roulants en aluminium laqué blanc teinte au choix du "
            "maître d'ouvrage, profondeur 45 mm, épaisseur minimale 12/10ème.",
            "coulisses pour volets roulants en aluminium laqué blanc teinte au choix du maître "
            "d'ouvrage, profondeur 45 mm, épaisseur minimale 12/10ème",
        ),
        (  # the curtain keeps the material named before its slats
            "Le tablier de volet roulant PVC (VR) à lames double paroi de 40 mm, lame finale en "
            "aluminium.",
            "tablier de volet roulant PVC (VR) à lames double paroi de 40 mm, lame finale en "
            "aluminium",
        ),
    ],
)
def test_a_shutter_part_is_read_whole_from_its_own_name(body: str, value: str) -> None:
    assert value in _values(_extract(body), F.SHUTTERS)


def test_a_shutter_box_sentence_is_read_as_the_box() -> None:
    shutters = _values(
        _extract(
            "Le caisson de volet roulant isolé R = 1,8 m².K/W avec trappe de visite, "
            "manœuvre manuelle par treuil."
        ),
        F.SHUTTERS,
    )
    assert not any(v.lower().startswith("volet roulant") for v in shutters)
    assert "manœuvre manuelle par treuil" in shutters


@pytest.mark.parametrize(
    ("body", "value"),
    [
        ("Les vitrages des allèges seront feuilleté 1 face.", "feuilleté 1 face"),
        ("Vitrages bas des portes (feuilleté face extérieure).", "feuilleté face extérieure"),
        ("Prévoir un vitrage feuilleté sur les 2 faces.", "vitrage feuilleté sur les 2 faces"),
    ],
)
def test_safety_glass_is_read_with_the_faces_it_laminates(body: str, value: str) -> None:
    assert value in _values(_extract(body), F.SAFETY_GLAZING)


def test_safety_glass_naming_other_faces_is_kept_beside_the_first() -> None:
    glass = _values(
        _extract(
            "Les vitrages des allèges recevront un verre feuilleté face extérieure.\n"
            "Prévoir des vitrages de sécurité pour les portes vitrées (feuilleté 2 faces).\n"
            "Les impostes seront en verre feuilleté."
        ),
        F.SAFETY_GLAZING,
    )
    assert "feuilleté face extérieure" in glass and "feuilleté 2 faces" in glass
    assert "feuilleté" not in glass  # said again by the longer values


@pytest.mark.parametrize(
    "body",
    [
        "Châssis des sanitaires : VITRAGE NON FEUILLETE, 4/16/4.",
        "Les impostes recevront une glace non feuilletée.",
        "Le verre des cloisons ne sera pas trempé.",
        "Vitrage non-feuilleté de type VX 12 ou équivalent.",
    ],
)
def test_glass_said_not_to_be_laminated_or_toughened_is_no_safety_glass(body: str) -> None:
    assert _values(_extract(body), F.SAFETY_GLAZING) == set()


def test_safety_glass_is_still_read_beside_glass_said_not_to_be_laminated() -> None:
    glass = _values(
        _extract("Vitrage non feuilleté pour les châssis fixes, vitrage feuilleté 44.2 en allège."),
        F.SAFETY_GLAZING,
    )
    assert glass == {"vitrage feuilleté 44.2"}


def test_a_choice_line_gives_way_to_the_part_the_text_below_supplies() -> None:
    body = (
        "c) Crémone ou bouton de tirage :\n\n"
        "Il sera prévu une crémone selon le nuancier du fabricant.\n\n"
        "Paumelles en acier inoxydable.\n"
    )
    hardware = _values(_extract(body, "4.2 Porte-fenêtre de la salle"), F.HARDWARE)
    assert hardware == {"crémone", "Paumelles en acier inoxydable"}
    # a part named in passing beside described ones is still no requirement
    passing = "Paumelles en acier inoxydable.\n\nLes serrures seront livrées avec une crémone.\n"
    assert _values(_extract(passing), F.HARDWARE) == {"Paumelles en acier inoxydable"}
    # the same label run into the sentences around it, as a PDF's joined lines read
    joined = (
        "Les ouvrants recevront une butée limitant l'ouverture. b) Verrou ou poignée à clé : "
        "Pour manœuvrer ces ouvrants il sera prévu une crémone selon le nuancier du fabricant."
    )
    hardware = _values(_extract(joined, "4.2 Porte-fenêtre de la salle"), F.HARDWARE)
    assert hardware == {"butée limitant l'ouverture", "crémone"}
    # a label whose colon leads to its own spec offers no choice
    spec = "- Poignée ou béquille : en aluminium laqué\n"
    assert _values(_extract(spec, "4.2 Porte-fenêtre de la salle"), F.HARDWARE)


def test_installation_skips_other_lots_work_and_how_a_part_is_fitted() -> None:
    other = "La membrane d'étanchéité à l'air des doublages sera à la charge du lot cloisons."
    assert not _values(_extract(other), F.INSTALLATION)
    done_by = "Bandes d'étanchéité périphériques fournies et posées par le lot gros œuvre."
    assert not _values(_extract(done_by), F.INSTALLATION)
    ours = "Le calfeutrement par mousse imprégnée sera à la charge du lot menuiseries extérieures."
    assert _values(_extract(ours), F.INSTALLATION)
    part = "Verrou à levier en aluminium, pose en applique sur l'ouvrant."
    assert not _values(_extract(part), F.INSTALLATION)
    closers = "Fermes-portes à bras compas, pose en applique côté intérieur."
    assert not _values(_extract(closers), F.INSTALLATION)
    equipment = "Compris équipements de porte décrits ci-après, pose en applique."
    assert not _values(_extract(equipment), F.INSTALLATION)
    assert _values(_extract("Les fenêtres seront en pose en applique intérieure."), F.INSTALLATION)


def test_the_sealant_s_class_ends_after_its_last_whole_part() -> None:
    long = (
        "Les mastics seront de première catégorie, de teinte grise, mis en œuvre sur fond de "
        "joint en mousse de polyéthylène."
    )
    assert _values(_extract(long, "2.4 Calfeutrements"), F.INSTALLATION) == {
        "mastics seront de première catégorie, de teinte grise"
    }
    short = "Les mastics seront de première catégorie, mis en œuvre sur fond de joint."
    assert _values(_extract(short, "2.4 Calfeutrements"), F.INSTALLATION) == {
        "mastics seront de première catégorie, mis en œuvre sur fond de joint"
    }


def test_installation_reads_the_air_tightness_membrane_fitted_with_the_frame() -> None:
    membrane = (
        "Les châssis seront posés avec une membrane assurant l'étanchéité à l'air entre "
        "dormant et gros œuvre."
    )
    want = {"membrane assurant l'étanchéité à l'air"}
    assert _values(_extract(membrane), F.INSTALLATION) == want
    roof = "La membrane d'étanchéité à l'air de la toiture sera posée sous les chevrons."
    assert not _values(_extract(roof), F.INSTALLATION)


def test_a_shutter_value_ends_on_a_whole_part_and_outside_a_bracket() -> None:
    heading = "5.3 Volets roulants des chambres"
    listed = (
        "- coulisses en aluminium extrudé laqué, joint brosse, coulisse fermée en haut, "
        "glissières à joint\n"
    )
    assert "coulisses en aluminium extrudé laqué, joint brosse, coulisse fermée en haut" in (
        _values(_extract(listed, heading), F.SHUTTERS)
    )
    near = (
        "- commande par interrupteur filaire à chaque baie du hall (modèle du fabricant retenu)\n"
    )
    assert _values(_extract(near, heading), F.SHUTTERS) == {near[2:-1]}
    far = (
        "- commande par interrupteur filaire à chaque baie (modèle identique à celui retenu pour "
        "les autres bâtiments du groupe scolaire et validé par la maîtrise d'œuvre)\n"
    )
    assert _values(_extract(far, heading), F.SHUTTERS) == {
        "commande par interrupteur filaire à chaque baie"
    }
    # a window cut inside the word after a comma drops that word
    sentence = (
        "Les volets roulants seront à lames aluminium double paroi, coffre intérieur isolé de "
        "type demi-linteau, coulisses aluminium à joint, motorisation radio par télécommande."
    )
    shutters = _values(_extract(sentence), F.SHUTTERS)
    assert not any(v.endswith(", motorisation") for v in shutters), shutters
    assert any(v.endswith("coulisses aluminium à joint") for v in shutters), shutters


def test_a_glazing_type_reads_its_thickness_and_whole_end_words() -> None:
    listed = (
        "Double vitrage de 24mm avec certificat CEKAL composé de :\n"
        "Vitrage extérieur clair 4mm.\n"
        "Lame d'air de 16mm avec remplissage Argon à 90%.\n"
    )
    assert "Double vitrage de 24mm" in _values(_extract(listed), F.GLAZING_TYPE)
    assert not any(v.endswith("Vitrage") for v in _values(_extract(listed), F.GLAZING_TYPE))
    coated = "Les châssis recevront un double vitrage 4/16/4 ITR, remplissage argon."
    assert "double vitrage 4/16/4 ITR" in _values(_extract(coated), F.GLAZING_TYPE)


def test_a_named_product_is_not_the_glass_s_when_a_device_comes_before_it() -> None:
    glass = "Vitrage feuilleté 44.2 de marque Stadip ou équivalent."
    assert "marque Stadip ou équivalent" in _values(_extract(glass), F.SAFETY_GLAZING)
    far = (
        "Les vitrages du hall seront résistants aux chocs (balles, coups), de marque Vitrex"
        " ou équivalent, en verre feuilleté."
    )
    assert "marque Vitrex ou équivalent" in _values(_extract(far), F.SAFETY_GLAZING)
    device = (
        "Un cadre en acier avec vitrage coupe-feu, équipé d'un système d'ouverture manuelle"
        " de type Rapido ou équivalent, en verre feuilleté."
    )
    assert not any("Rapido" in v for v in _values(_extract(device), F.SAFETY_GLAZING))
    led = "Système de vitrage feuilleté de marque Vitrex ou équivalent."
    assert "marque Vitrex ou équivalent" in _values(_extract(led), F.SAFETY_GLAZING)
    vent = (
        "La fourniture et la pose d'un châssis de désenfumage de type Rapido ou équivalent, "
        "avec vitrage feuilleté."
    )
    assert _values(_extract(vent), F.SAFETY_GLAZING) == {"vitrage feuilleté"}
    vent_glass = "Le châssis de désenfumage sera de type Rapido ou équivalent, avec double vitrage."
    assert _values(_extract(vent_glass), F.GLAZING_TYPE) == {"double vitrage"}


def test_a_projecting_sash_and_a_paint_finish_are_read() -> None:
    projecting = "Fenêtre de toit à ouverture par projection, commande manuelle."
    assert _values(_extract(projecting), F.OPENING_TYPE) == {"ouverture par projection"}
    assert not _values(_extract("Les stores à projection seront motorisés."), F.OPENING_TYPE)
    paint = "Châssis bois : application d'une couche de finition de peinture blanche."
    assert _values(_extract(paint), F.FINISH) == {"couche de finition de peinture blanche"}
    painter = "La peinture de finition des menuiseries sera réalisée par le lot peinture."
    assert not _values(_extract(painter), F.FINISH)
    scope = "Pour les châssis, la peinture de finition est également à la charge du présent lot."
    assert not _values(_extract(scope), F.FINISH)


def test_a_marking_clause_names_no_safety_glass() -> None:
    marking = "Les vitrages feuilletés devront rester identifiables une fois posés."
    assert not _values(_extract(marking), F.SAFETY_GLAZING)
    assert _values(_extract("Vitrage feuilleté 44.2 sur les deux faces."), F.SAFETY_GLAZING)


def test_a_list_of_timber_standards_names_no_frame_material() -> None:
    for standard in (
        "- Bois lamellé-collé : NF EN 14080",
        "- Bois massif aboutés : EN 15497",
        "- Bois dans les fenêtres et portes extérieures : NF EN 14220",
    ):
        assert not _values(_extract(standard), F.FRAME_MATERIAL), standard
    assert _values(_extract("Menuiseries en bois massif de pin."), F.FRAME_MATERIAL) == {"Bois"}


def test_a_steel_sash_and_frame_give_the_frame_material() -> None:
    def frame(body: str) -> set[str]:
        return _values(_extract(body), F.FRAME_MATERIAL)

    assert frame("Ouvrant et dormant en tôle pliée acier de 2 mm d'épaisseur.") == {"Acier"}
    assert frame("Dormants en acier galvanisé, ouvrants à la française.") == {"Acier"}
    # a PVC frame's steel stiffeners make no steel window
    assert "Acier" not in frame("Profilés PVC, renforts du dormant en acier galvanisé.")


def test_a_frame_named_by_its_own_name_gives_its_material() -> None:
    steel = "Fenêtre de toit : cadre en acier avec meneau central, ouverture par projection."
    assert _values(_extract(steel), F.FRAME_MATERIAL) == {"Acier"}
    either = "Un cadre métallique (acier galvanisé ou aluminium) avec vitrage coupe-feu."
    assert _values(_extract(either), F.FRAME_MATERIAL) == {"Acier galvanisé ou aluminium"}
    assert not _values(_extract("Pré-cadre en acier galvanisé scellé."), F.FRAME_MATERIAL)


def test_a_colour_said_by_another_or_left_to_a_choice_is_read() -> None:
    def colour(body: str) -> set[str]:
        return _values(_extract(body), F.COLOR)

    # a colour said only by another's names none to price: the keys seldom hold it
    assert not colour("Châssis fixes, teinte dito menuiseries extérieures.")
    assert not colour("Volets battants, teinte et profils identiques à l'existant.")
    assert colour("Coloris de la gamme RAL standard au choix du maître d'œuvre.") == {
        "Coloris de la gamme RAL standard au choix du maître d'œuvre"
    }
    assert colour("Coloris selon les indications des plans et choix du maître d'œuvre.") == {
        "Coloris selon les indications des plans et choix du maître d'œuvre"
    }
    assert colour("Teintes à prévoir dans tout le nuancier RAL, au choix du maître d'œuvre.") == {
        "Teintes à prévoir dans tout le nuancier RAL, au choix du maître d'œuvre"
    }
    assert not colour("Joints de teinte identique aux profilés.")  # a joint's, no frame's
    assert not colour("Vitrophanie, teinte de la gamme du fabricant au choix du maître d'œuvre.")
    film = _extract("Modèle et couleur au choix de la maîtrise d'œuvre.", "2.5.3 Vitrophanie")
    assert not _values(film, F.COLOR)  # the film's, by its article's title
    assert colour("Modèle et couleur au choix de la maîtrise d'œuvre.") == {
        "couleur au choix de la maîtrise d'œuvre"
    }
    # a RAL code is given: what is left to choose is the aspect, or nothing
    assert colour("Thermolaquage, teinte RAL 7016 selon choix de l'architecte.") == {"RAL 7016"}
    assert colour("Teinte RAL 8019, aspect mat ou satiné au choix de l'architecte.") == {"RAL 8019"}


def test_every_ral_code_of_a_list_is_read() -> None:
    def colour(body: str) -> set[str]:
        return _values(_extract(body), F.COLOR)

    assert colour("Coloris des lames et des coulisses RAL 8004 ou 8003.") == {
        "RAL 8004",
        "RAL 8003",
    }
    assert colour("Teinte RAL 9010/7016.") == {"RAL 9010", "RAL 7016"}
    assert colour("Teintes RAL 9006, 7016 et 7022.") == {"RAL 9006", "RAL 7016", "RAL 7022"}
    # a size after a code is no code
    assert colour("Teinte RAL 7016 et 1200 mm de large.") == {"RAL 7016"}


def test_a_joinery_set_and_a_blind_s_slats_give_their_material() -> None:
    def frame(body: str, heading: str = "2.1 Menuiseries extérieures") -> set[str]:
        return _values(_extract(body, heading), F.FRAME_MATERIAL)

    assert frame("Ensemble menuisé en acier thermolaqué, un vantail et une partie fixe.") == {
        "Acier"
    }
    blinds = "2.4 Volets roulants"
    assert frame("Tablier à lames en aluminium laqué, coulisses en acier.", blinds) == {"Aluminium"}
    assert frame("Lames alu double paroi.", "2.5 Brise-soleil orientables") == {"Aluminium"}
    assert frame("Volets battants en chêne massif.", "2.6 Volets battants") == {"Bois"}
    assert frame(
        "Rideau à lames pleines agrafées en acier galvanisé.", "2.7 Rideau métallique"
    ) == {"Acier"}
    assert not frame("Lames de bardage en aluminium.", "2.8 Mur-rideau")
    # a window's article, a window named beside its blind, a blind's box
    assert not frame("Tablier à lames en aluminium.", "2.1 Fenêtres")
    assert not frame("Fenêtres avec volets roulants à lames en aluminium.", blinds)
    assert not frame("Volets roulants avec coffre en PVC.", blinds)


def test_fire_resisting_glass_is_a_glazing_type() -> None:
    fire = "Châssis fixe en acier avec vitrage coupe-feu EI 30, posé en applique."
    assert _values(_extract(fire), F.GLAZING_TYPE) == {"vitrage coupe-feu EI 30"}
    assert _values(_extract("Un cadre en acier avec vitrage feu."), F.GLAZING_TYPE) == {
        "vitrage feu"
    }


def test_the_usual_ways_of_opening_are_read() -> None:
    def kind(body: str, heading: str = "2.2 Fenêtres") -> set[str]:
        return _values(_extract(body, heading), F.OPENING_TYPE)

    assert kind("Châssis pivotants à axe horizontal.") == {"Châssis pivotants à axe horizontal"}
    assert kind("Porte à frappe un vantail.", "2.5 Portes") == {"Porte à frappe"}
    assert kind("Fenêtres à guillotine en bois.") == {"Fenêtres à guillotine"}
    assert kind("Baie oscillo-coulissante.") == {"oscillo-coulissante"}
    assert kind("Fenêtre 2 vantaux.") == {"Fenêtre 2 vantaux"}
    # leaves are read with how they open, as an estimator writes the type
    assert "Fenêtres 2 vantaux ouvrants à la française" in kind(
        "Fenêtres 2 vantaux ouvrants à la française."
    )
    assert "Porte à deux vantaux ouvrant à la française" in kind(
        "Porte à deux vantaux ouvrant à la française.", "2.5 Portes"
    )
    assert kind("Baie vitrée fixe.") == {"Baie vitrée fixe"}
    assert kind("Fenêtre de toit à rotation.") == {"Fenêtre de toit à rotation"}
    # a schedule's shorthand is the same value as the words it stands for
    assert kind("Fenêtres OF 2 vantaux.") == {"ouvrant à la française"}
    assert kind("Fenêtres type OB/OF.") == {"oscillo-battant", "ouvrant à la française"}
    # a fixed part said where it sits is one type, not two
    assert kind("Parties fixes en allège.") == {"Parties fixes en allège"}
    # fixed parts in general, and the windows a blind is fitted to, are no item's type
    assert not kind("Les menuiseries seront composées d'ouvrants et de parties fixes.")
    assert not kind("Pose devant les châssis vitrés OB du séjour.", "2.6 Volets roulants")
    # a sensor names the openings it watches; a half-fixed leaf is a part of a door
    assert "oscillo-battant" not in kind("Détecteur d'ouverture sur les châssis OB du séjour.")
    assert "Vantail semi-fixe" not in kind(
        "Vantail semi-fixe avec verrou haut et bas.", "2.5 Portes"
    )
    # a hinge, a floor pivot, a part's scope, a removal or a fastening opens nothing
    assert not kind("Fiches pivotantes en acier.")
    assert not kind("Les portes seront équipées de pivots de sol.", "2.5 Portes")
    assert not kind("Paumelles pour fenêtres 2 vantaux.")
    assert not kind("Dépose des fenêtres fixes existantes.")
    assert not kind("Le châssis fixé au gros oeuvre.")


def test_a_u_value_said_for_its_element_or_in_words() -> None:
    def uw(body: str, heading: str = "2.1 Menuiseries extérieures") -> set[float]:
        return _numbers(_extract(body, heading), F.UW)

    assert uw("Uw fenêtre ≤ 1,4 W/m².K.") == {1.4}
    assert uw("Uw des portes-fenêtres et fenêtres : 1,5 W/m².K.") == {1.5}
    assert uw("Ud de la porte d'entrée = 1,7 W/m².K.") == {1.7}
    assert uw("U w ≤ 1,2 W/m².K.") == {1.2}
    assert uw("Uw max = 1,6.") == {1.6}
    assert uw("Uw ⩽ 1,1 W/m².K.") == {1.1}
    assert uw("Le coefficient de transmission thermique de la fenêtre sera de 1,3 W/m².K.") == {1.3}
    # the glass's value, the old windows' or a figure with no unit is no Uw
    assert not uw("Le coefficient de transmission thermique du vitrage sera de 1,0 W/m².K.")
    assert not uw("Uw des menuiseries existantes : 4,8 W/m².K.")
    assert not uw("Le coefficient thermique de la fenêtre sera de 1,3.")
    # no sign between the symbol and its value, a sign in words, other ways to write the unit
    assert uw("Performance : Ud 1,6 W/m².K.") == {1.6}
    assert uw("Uw 1.15 W/m².°C au plus.") == {1.15}
    assert uw("Coefficient Uw des baies :   < ou égal à 1,35 W/m²°K.") == {1.35}
    assert uw("Coefficient Uw de toutes les portes vitrées : inférieure ou égale à 1,9.") == {1.9}
    # a bare symbol in words counts in the element's own article, not in a panel's
    assert uw("Coefficient de transmission thermique U < 1,7 W/m².K.", "2.5 Portes") == {1.7}
    assert not uw("Coefficient de transmission thermique U < 0,6 W/m².K.", "2.7 Panneaux")
    # a second value for another part of the works
    assert uw("Uw ≤ 1,3 W/m².K pour le bâtiment neuf et 1,7 pour la partie conservée.") == {
        1.3,
        1.7,
    }


def test_a_door_s_hinges_stops_and_bolts_are_hardware() -> None:
    def hardware(body: str) -> set[str]:
        return _values(_extract(body, "2.5 Portes extérieures"), F.HARDWARE)

    assert hardware("Charnières inox, trois par vantail.") == {"Charnières inox"}
    assert hardware("Butoir de sol en caoutchouc.") == {"Butoir de sol en caoutchouc"}
    assert hardware("Fermes-portes à bras compas.") == {"Fermes-portes à bras compas"}
    assert hardware("Verrouillage par pêne dormant.") == {"pêne dormant"}
    assert hardware("Dispositif de maintien de la porte ouverte.") == {
        "Dispositif de maintien de la porte ouverte"
    }


def test_a_blind_s_manual_override_and_outer_gtot_are_shutter_values() -> None:
    def parts(body: str) -> set[str]:
        return _values(_extract(body, "2.6 Protections solaires"), F.SHUTTERS)

    assert "commande débrayable" in parts("Moteur à commande débrayable de secours.")
    assert parts("Facteur gtot ext ≤ 0,15.") == {"gtot ext ≤ 0,15"}
    # a bottom bar is a part of every blind: the keys leave it out
    assert not parts("Barre de charge lestée.")


def test_more_fitting_and_sealing_wordings_are_installation() -> None:
    def fitting(body: str, heading: str = "2.3 Mise en oeuvre") -> set[str]:
        return _values(_extract(body, heading), F.INSTALLATION)

    assert fitting("Profils posés sur chevêtres bois.") == {"posés sur chevêtres bois"}
    assert fitting("Cadre posé dans la feuillure existante.") == {
        "posé dans la feuillure existante"
    }
    assert fitting("Joint mousse imprégnée en périphérie.") == {
        "Joint mousse imprégnée en périphérie"
    }
    assert fitting("Mastic acrylique labellisé SNJF.", "2.3 Calfeutrement") == {
        "Mastic acrylique labellisé SNJF"
    }
    # a peripheral joint is as often the sash's gasket as the seal to the wall
    assert not fitting("Joint périphérique entre dormant et maçonnerie.")


def test_words_written_without_their_accents_are_read() -> None:
    assert _values(_extract("CREMONE ENCASTREE 3 POINTS."), F.HARDWARE) == {
        "CREMONE ENCASTREE 3 POINTS"
    }
    assert "Pose en applique interieure" in _values(
        _extract("Pose en applique interieure."), F.INSTALLATION
    )
    # a heading in capitals about removal names works, not the existing building
    reqs = _extract("Fenêtres neuves en PVC blanc.", "2.1 DEPOSE DES MENUISERIES EXISTANTES")
    assert _values(reqs, F.FRAME_MATERIAL) == {"PVC"}


def test_a_shutter_s_listed_parts_are_read_under_a_lead_in_that_names_it() -> None:
    body = (
        "Fenêtres en aluminium laqué.\n\n"
        "Volets roulants intégrés comprenant :\n"
        "- tablier en lames d'aluminium double paroi\n"
        "- moteur radio avec fin de course\n"
    )
    assert {"tablier en lames d'aluminium double paroi", "moteur radio avec fin de course"} <= (
        _values(_extract(body, "2.2 Fenêtres aluminium"), F.SHUTTERS)
    )
    # a window's own list names no shutter, even under a paragraph that does
    assert not _values(
        _extract("Fenêtres en aluminium comprenant :\n- commandes à levier\n", "2.2 Fenêtres"),
        F.SHUTTERS,
    )
    body = (
        "Les volets seront posés après les fenêtres.\n\n"
        "Les fenêtres comprendront :\n- commandes à levier\n- lames de ventilation\n"
    )
    said = _values(_extract(body, "2.2 Fenêtres"), F.SHUTTERS)
    assert not said & {"commandes à levier", "lames de ventilation"}


def test_a_shutter_component_described_at_more_length_elsewhere_is_said_once() -> None:
    text = (
        "# 4 Occultations\n\n## 4.1 Volets roulants des chambres\n\n"
        "Volets roulants à lames en aluminium, moteur électrique.\n\n## 4.2 Motorisation\n\n"
        "Moteur électrique à couple motoréducteur, commande filaire.\n"
    )
    document, _ = parse_document(text.encode(), "cctp.md")
    shutters = _values(extract_with_rules(chunk_document(document)), F.SHUTTERS)
    assert any(v.startswith("Moteur électrique à couple motoréducteur") for v in shutters)
    assert "moteur électrique" not in shutters


def test_a_shutter_s_end_slat_is_no_part_of_its_own() -> None:
    body = (
        "Composition :\n- lames aluminium double paroi\n- lame finale en aluminium extrudé\n"
        "- lames finales renforcées\n"
    )
    shutters = _values(_extract(body, "2.6 Volets roulants"), F.SHUTTERS)
    assert "lames aluminium double paroi" in shutters
    assert not any("finale" in v for v in shutters)


def test_a_door_s_access_control_is_left_to_the_electrician() -> None:
    hardware = _values(
        _extract("Porte du hall avec lecteur de badge et bouton poussoir de sortie."),
        F.HARDWARE,
    )
    assert not any("bouton" in v or "lecteur" in v for v in hardware)


def test_tierce_without_its_accent_divides_a_door_only_beside_it() -> None:
    assert not _values(_extract("Une tierce entreprise réalisera les essais."), F.OPENING_TYPE)
    assert "Porte tierce" in _values(_extract("Porte tierce vitrée."), F.OPENING_TYPE)
    assert "2 vantaux tierce" in _values(_extract("Portail de 2 vantaux tierce."), F.OPENING_TYPE)


def test_a_blind_s_fabric_is_read_by_its_maker() -> None:
    assert _values(
        _extract("Toile Dickson Velarix 86, coloris gris.", "2.6 Stores"), F.SHUTTERS
    ) >= {"Toile Dickson Velarix 86"}


def test_a_fabric_is_read_beside_the_word_toile_or_with_its_range_before_its_maker() -> None:
    def shutters(body: str, heading: str = "2.6 Équipements") -> set[str]:
        return _values(_extract(body, heading), F.SHUTTERS)

    assert shutters("Toiles de type Soltis 92, coloris blanc.") == {"Toiles de type Soltis 92"}
    assert "Type Lumera 7 de Mermet" in shutters(
        "Type Lumera 7 de Mermet, coloris sable.", "2.6 Stores"
    )
    assert not shutters("Fournisseur Dickson pour les rideaux de scène.")
    # the blind, its maker and its model are read apart: the fabric is not read again
    said = shutters("Store occultant de type Velarix 86 de chez Ferrari.", "2.6 Stores")
    assert said == {"Store occultant de type Velarix 86", "Ferrari"}


def test_a_fabric_ends_with_its_range_and_is_never_a_profile() -> None:
    reqs = _extract("Type Lumera 7 de Mermet ou équivalent.", "2.6 Équipements")
    assert _values(reqs, F.SHUTTERS) == {"Type Lumera 7 de Mermet"}
    assert not _values(reqs, F.PROFILE_SYSTEM)
    said = _values(
        _extract("Stores en Soltis 86 sur la face extérieure.", "2.6 Stores"), F.SHUTTERS
    )
    assert "Soltis 86" in said
    assert not any(v.startswith("Soltis 86 sur") for v in said), said


def test_fitting_said_with_mise_en_place_or_a_verb_and_removal_of_what_exists() -> None:
    def fitting(body: str) -> set[str]:
        return _values(_extract(body, "2.3 Mise en oeuvre"), F.INSTALLATION)

    assert fitting("Mise en place en applique extérieure.") == {
        "Mise en place en applique extérieure"
    }
    assert fitting("La pose sera réalisée en tunnel.") == {"pose sera réalisée en tunnel"}
    assert fitting("Dépose et enlèvement des menuiseries existantes.") == {
        "Dépose et enlèvement des menuiseries existantes"
    }
    # what the new frames replace is said elsewhere: no removal without the existing ones
    assert not fitting("Dépose et enlèvement des fenêtres en bois.")


def test_fitting_said_after_its_subject_and_not_on_into_the_next_sentence() -> None:
    def fitting(body: str) -> set[str]:
        return _values(_extract(body, "2.3 Mise en oeuvre"), F.INSTALLATION)

    assert fitting(
        "La mise en place, sur appui fourni par le lot maçonnerie, se fera en applique extérieure."
    ) == {"se fera en applique extérieure"}
    assert fitting("La mise en place se fera en tunnel.") == {"mise en place se fera en tunnel"}
    # a PDF dropped the point: the value stops before the next sentence
    assert "pose en applique sur parois avec doublage" in fitting(
        "Fenêtres en pose en applique sur parois avec doublage Les joints seront traités."
    )
    # a part fixed to the leaf is no fitting of the frame
    assert not fitting("Le verrou, dont la pose est décrite ci-après, se fera en applique.")


def test_a_blind_motor_s_sensors_are_the_blind_s_and_a_plus_sign_parts_two_parts() -> None:
    # a blind's motor article: what its motor detects is the blind's, not a door's
    blind = _extract(
        "Ce moteur aura un arrêt automatique en fin de course et une détection d'obstacle.",
        "3.6 Volets roulants électriques",
    )
    assert not _values(blind, F.HARDWARE)
    door = _extract(
        "2 radars hyperfréquences + sélecteur mural à clé. Détecteurs de mouvement et"
        " présence en partie haute.",
        "3.2 Porte coulissante automatique",
    )
    assert _values(door, F.HARDWARE) == {
        "2 radars hyperfréquences",
        "sélecteur mural à clé",
        "Détecteurs de mouvement et présence",
    }


def test_a_part_named_to_place_another_or_handed_back_is_none_to_supply() -> None:
    reqs = _extract(
        "Dépose des serrures existantes, remise des cylindres au maître d'ouvrage.\n\n"
        "Le contact sera fixé à l'aplomb de la poignée. Renfort au droit des paumelles.\n\n"
        "Poignée de tirage en inox brossé."
    )
    assert _values(reqs, F.HARDWARE) == {"Poignée de tirage en inox brossé"}


def test_a_blind_box_its_curtain_and_the_protected_bay_s_solar_factor_are_read() -> None:
    box = _extract(
        "Caisson étanche avec isolation acoustique de 25 mm d'épaisseur.\n\n"
        "Caisson visitable en sous-face pour l'entretien.",
        "3.5 Fenêtres avec VR intégrés",
    )
    assert _values(box, F.SHUTTERS) >= {
        "Caisson étanche avec isolation acoustique de 25 mm d'épaisseur",
        "Caisson visitable en sous-face",
    }
    # the curtain names the shutter its slats belong to
    curtain = _extract("Tablier : lames à double paroi en aluminium laqué.", "6.1 Généralités")
    assert "lames à double paroi en aluminium laqué" in _values(curtain, F.SHUTTERS)
    bay = _extract("Facteur solaire de la baie protégée ≤ 0,12 pour les bureaux exposés.")
    assert "Facteur solaire de la baie protégée ≤ 0,12" in _values(bay, F.SHUTTERS)


def test_fitting_into_the_external_insulation_and_frames_set_before_the_floor() -> None:
    reqs = _extract(
        "Les fenêtres seront posées dans l'isolant, sur consoles réglables.\n\n"
        "Montage intégré dans l'isolation par l'extérieur pour les façades nord.\n\n"
        "Huisseries métalliques posées sur dalle brute avant carrelage."
    )
    assert _values(reqs, F.INSTALLATION) >= {
        "posées dans l'isolant",
        "Montage intégré dans l'isolation par l'extérieur",
        "posées sur dalle brute avant carrelage",
    }


def test_a_blind_article_keeps_one_of_its_box_wordings() -> None:
    reqs = _extract(
        "Coffre tunnel en PVC isolé. Coffre pour support de l'enduit extérieur.",
        "3.4 Volets roulants",
    )
    boxes = {v for v in _values(reqs, F.SHUTTERS) if v.lower().startswith("coffre")}
    assert len(boxes) == 1, boxes


def test_a_standards_list_is_split_into_its_codes_whatever_its_form() -> None:
    reqs = _extract(
        "Les ouvrages seront conformes aux normes NF DTU 48.2 P1-1, P1-2 et P3, "
        "NF EN 4711 à 4714, NF Q 47-118-1 et 2 et NF EN 13777-1 et -3.\n\n"
        "Essais selon les normes NF R 61234 et R 61235, NF K 53210 et 64320, "
        "NF W 47-118-1, W 47-119-2.\n\n"
        "Voir aussi les normes PR-EN 4433/4434 et XP P 47 118/119."
    )
    assert _values(reqs, F.STANDARDS) >= {
        "NF DTU 48.2 P1-1",
        "NF DTU 48.2 P1-2",
        "NF DTU 48.2 P3",
        "NF EN 4711",
        "NF EN 4714",
        "NF Q 47-118-1",
        "NF Q 47-118-2",
        "NF EN 13777-1",
        "NF EN 13777-3",
        "NF R 61234",
        "NF R 61235",
        "NF K 53210",
        "NF K 64320",
        "NF W 47-118-1",
        "NF W 47-119-2",
        "PR-EN 4433",
        "PR-EN 4434",
        "XP P 47 118",
        "XP P 47 119",
    }


def test_a_number_after_a_standard_that_counts_or_measures_is_no_code() -> None:
    reqs = _extract(
        "Fenêtres conformes à la norme NF EN 13777-1 et 2 vantaux ouvrant à la française. "
        "Essais selon la norme NF EN 4711 à 2000 m d'altitude."
    )
    values = _values(reqs, F.STANDARDS)
    assert "NF EN 13777-1" in values
    assert not {"NF EN 13777-2", "NF EN 2000"} & values, values


def test_the_glass_s_light_and_solar_figures_are_text_under_its_type() -> None:
    reqs = _extract(
        "Vitrages : Ug = 1,0 W/m².K ; Sg ≤ 0,37 ; TL ≥ 64 % ; réflexion lumineuse "
        "extérieure : ≤ 12 %.\n\n"
        "Le facteur solaire du vitrage sera inférieur à 0,42 et 0,47 < g < ou = 0,58.\n\n"
        "Fenêtre et vitrage : Uw ≤ 1,3 ; Sw ≥ 0,36 ; TL ≥ 0,55."
    )
    figures = _values(reqs, F.GLAZING_TYPE)
    assert figures >= {
        "Sg ≤ 0,37",
        "TL ≥ 64 %",
        "réflexion lumineuse extérieure : ≤ 12 %",
        "facteur solaire du vitrage sera inférieur à 0,42",
        "0,47 < g < ou = 0,58",
    }
    assert "TL ≥ 0,55" not in figures  # the window's, beside its Uw and Sw
    assert _numbers(reqs, F.SW) == {0.36}


def test_a_list_item_takes_its_context_from_the_list_s_lead_in() -> None:
    reqs = _extract(
        "Porte coulissante automatique à deux vantaux, fourniture et pose y compris :\n\n"
        "- détection d'ouverture et sécurités de présence ;\n"
        "- sélecteur de programmes à clé.\n\n"
        "Châssis pare-flammes, compris :\n\n"
        "- vitrage et cadre E 30 ;",
        "3.2 Porte du hall",
    )
    assert _values(reqs, F.HARDWARE) >= {
        "détection d'ouverture et sécurités de présence",
        "sélecteur de programmes à clé",
    }
    assert "E 30" in _values(reqs, F.FIRE_RATING)


def test_the_fire_regulation_s_instructions_and_articles_are_regulation() -> None:
    reqs = _extract(
        "Les façades respecteront l'IT 249 et la règle du C+D. "
        "Les portes du hall seront conformes à l'article CO 48 du règlement de sécurité."
    )
    assert _values(reqs, F.REGULATION) >= {"IT 249", "règle du C+D", "CO 48"}
    assert "IT 249" not in _values(reqs, F.STANDARDS)


def test_xp_and_fd_codes_written_without_their_letter() -> None:
    reqs = _extract("Essais selon les normes XP 47-118/119 et FD 47 120.")
    assert _values(reqs, F.STANDARDS) >= {"XP 47-118", "XP 47-119", "FD 47 120"}


def test_a_threshold_is_an_accessibility_item_by_its_own_words() -> None:
    def access(body: str) -> set[str]:
        return _values(_extract(body), F.ACCESSIBILITY)

    # two thresholds in one sentence: only the one said accessible is the PMR one
    assert access(
        "Seuil ou bavette en tôle d'aluminium 20/10, seuil plat conforme à l'accessibilité PMR."
    ) == {"seuil plat conforme à l'accessibilité PMR"}
    # a sill's width is no step a wheelchair crosses
    assert access("Seuil en pierre de 12 cm de largeur.") == set()
    assert access("Accessibilité PMR : seuil plat en aluminium anodisé.") == {
        "seuil plat en aluminium anodisé"
    }


def test_a_door_s_useful_or_nominal_passage_is_read() -> None:
    def access(body: str) -> set[str]:
        return _values(_extract(body), F.ACCESSIBILITY)

    assert access("Passage utile de 90 cm.") == {"Passage utile de 90 cm"}
    assert "passage nominal de 93cm" in access("Porte d'entrée, passage nominal de 93cm.")


def test_a_threshold_ends_before_the_next_line_s_item() -> None:
    def access(body: str, heading: str = "2.1 Menuiseries extérieures") -> set[str]:
        return _values(_extract(body, heading), F.ACCESSIBILITY)

    assert access("Porte de service avec seuil plat de 2 cm Ferme-porte à bras compas.") == {
        "seuil plat de 2 cm"
    }
    # what the threshold is for goes on, capitalised or not
    assert access("Seuil extra-plat respectant la réglementation Accessibilité en vigueur.") == {
        "Seuil extra-plat respectant la réglementation Accessibilité en vigueur"
    }
    # the threshold that names its purpose is the article's, not a longer one beside it
    body = (
        "Seuil PMR - Ferrage par paumelles réglables.\n\n"
        "Seuil en aluminium anodisé posé sur la chape du rez-de-chaussée."
    )
    assert access(body, "2.1 Porte d'entrée accessible PMR") == {"Seuil PMR"}


def test_an_accessibility_height_is_a_reach_from_the_floor() -> None:
    def access(body: str) -> set[str]:
        return _values(_extract(body), F.ACCESSIBILITY)

    assert access("Les commandes seront placées à 1,20 m au-dessus du sol.") == {
        "commandes seront placées à 1,20 m au-dessus du sol"
    }
    # a sign's lettering, a handrail and a handle's length are no reach
    assert access("Hauteur du lettrage de la signalétique : 1,85 m.") == set()
    assert access("Hauteur maximale de la signalétique des portes : 1,40 m.") == set()
    assert access("Main courante fixée à une hauteur de 0,90 m.") == set()
    assert access("Poignée de tirage de 1,20 m de longueur.") == set()
    assert access("Poignée de tirage en inox, longueur 1,20 m.") == set()


def test_a_safety_glass_named_in_passing_is_no_requirement() -> None:
    def safety(body: str) -> set[str]:
        return _values(_extract(body), F.SAFETY_GLAZING)

    # the subject of its conformity, a quoted term, a metal's temper
    assert not safety("Les vitrages feuilletés seront conformes aux normes en vigueur.")
    assert not safety("Verre trempé : dimensions conformes à la norme de référence.")
    assert not safety('Les termes " vitrage feuilleté " et " vitrage trempé " sont définis.')
    assert not safety("Profilés en aluminium trempé, assemblés par équerres.")
    # a glass the text asks for, even with its standard
    assert "feuilletés" in safety("Les vitrages seront feuilletés, conformes au DTU 39.")
    assert "vitrage feuilleté 44.2" in safety("Portes avec vitrage feuilleté 44.2.")


def test_the_glass_s_plain_words_in_the_plural() -> None:
    reqs = _extract(
        "Vitrages : verres dépolis pour les sanitaires, vitrages peu émissifs ailleurs."
    )
    assert _values(reqs, F.GLAZING_TYPE) >= {"verres dépolis", "peu émissifs"}


def test_a_window_film_is_the_glass_s_unless_it_marks_the_door() -> None:
    reqs = _extract("Vitrophanie dégradée sur la face intérieure des vitrages du hall.")
    assert "Vitrophanie" in _values(reqs, F.GLAZING_TYPE)
    assert not _values(reqs, F.ACCESSIBILITY)
    reqs = _extract("Vitrophanie contrastée posée à 1,10 m pour les personnes malvoyantes.")
    assert _values(reqs, F.ACCESSIBILITY)
    assert "Vitrophanie" not in _values(reqs, F.GLAZING_TYPE)


def test_a_glass_named_glace_keeps_its_word() -> None:
    reqs = _extract("Remplacement de la glace claire du bureau par une glace dépolie.")
    assert "glace dépolie" in _values(reqs, F.GLAZING_TYPE)


def test_classes_run_together_a_product_word_in_a_build_up_and_a_colour_by_indication() -> None:
    reqs = _extract("Performances exigées pour les châssis : A3E6BVB3.")
    assert _values(reqs, F.AEV) == {"A*3 E*6B V*B3"}
    reqs = _extract("Vitrage isolant 33.2 phonique /14/6 argon pour les chambres.")
    assert "33.2 phonique /14/6" in _values(reqs, F.GLAZING_COMPOSITION)
    reqs = _extract("Profilés laqués, teinte selon les directives du maître d'oeuvre.")
    assert _values(reqs, F.COLOR) == {"teinte selon les directives du maître d'oeuvre"}


def test_a_list_of_dated_texts_gives_its_first_item_only() -> None:
    reqs = _extract(
        "Textes de référence :\n"
        "- Décret du 4 avril 1999 relatif aux bâtiments ;\n"
        "- Arrêté du 9 octobre 2004 relatif aux portes ;\n"
        "- Arrêté du 2 juin 1996 relatif aux façades."
    )
    assert _values(reqs, F.REGULATION) == {"Décret du 4 avril 1999"}
    # titles that run over several lines put the item above out of a few words' reach
    reqs = _extract(
        "Textes de référence :\n"
        "- Décret n° 99-123 du 4 avril 1999 relatif aux conditions d'accès des\n"
        "bâtiments d'habitation collectifs et des maisons individuelles lors de leur\n"
        "construction et modifiant le code ;\n"
        "- Arrêté du 9 octobre 2004 relatif aux portes ;\n"
        "Les châssis respecteront l'arrêté du 2 juin 1996 relatif aux façades."
    )
    assert "Décret n° 99-123 du 4 avril 1999" in _values(reqs, F.REGULATION)
    assert "Arrêté du 9 octobre 2004" not in _values(reqs, F.REGULATION)


def test_a_sealant_keeps_its_class_and_its_backing() -> None:
    def install(body: str) -> set[str]:
        return _values(_extract(body, heading="3.2 Pose"), F.INSTALLATION)

    assert install("Mastic polyuréthane de 1ère catégorie sur fond de joint en mousse.") == {
        "Mastic polyuréthane de 1ère catégorie sur fond de joint en mousse"
    }
    assert "Calfeutrement par mastic acrylique blanc, classe 12,5P, sur fond de joint" in install(
        "Calfeutrement par mastic acrylique blanc, classe 12,5P, sur fond de joint, au pourtour."
    )
    assert not install("Verre posé sur mastic silicone sur fond de joint.")


def test_a_listed_text_on_the_building_s_thermal_performance_is_kept() -> None:
    reqs = _extract(
        "Textes de référence :\n"
        "- Arrêté du 5 mars 2003 relatif aux bâtiments recevant du public ;\n"
        "- Arrêté du 8 avril 2007 relatif aux caractéristiques thermiques des bâtiments ;\n"
        "- Arrêté du 1er juillet 1998 relatif au bruit."
    )
    assert _values(reqs, F.REGULATION) == {"Arrêté du 5 mars 2003", "Arrêté du 8 avril 2007"}


def test_where_the_frame_sits_said_after_its_fitting() -> None:
    def install(body: str) -> set[str]:
        return _values(_extract(body, heading="4.1 Mise en oeuvre"), F.INSTALLATION)

    assert install("Pose : au nu extérieur.") == {"Pose : au nu extérieur"}
    assert install("Ensembles posés en tableau, suivant détails.") == {"posés en tableau"}
    assert install("Le titulaire posera les fenêtres en appliques extérieures.") == {
        "posera les fenêtres en appliques extérieures"
    }
    assert install("Dormants posés et fixés en feuillure.") == {"posés et fixés en feuillure"}
    # a sealant ends where a colon leads in to a reference
    assert install("Joint mastic silicone sur fond de joint : se reporter au détail 3.") == {
        "mastic silicone sur fond de joint"
    }


def test_the_lot_s_temporary_cylinders_are_a_part() -> None:
    reqs = _extract(
        "Le présent lot fournit des cylindres provisoires pour les portes d'accès.",
        heading="5.3 Quincaillerie",
    )
    assert any("cylindres provisoires" in v for v in _values(reqs, F.HARDWARE))
    reqs = _extract(
        "Les portes provisoires du chantier seront fermées.", heading="5.3 Quincaillerie"
    )
    assert not _values(reqs, F.HARDWARE)


def test_a_frame_s_position_is_no_closer_s_nor_hinges_fitting() -> None:
    def install(body: str, heading: str = "4.1 Mise en oeuvre") -> set[str]:
        return _values(_extract(body, heading=heading), F.INSTALLATION)

    assert not install("Ferme-porte hydraulique posé en applique sur la face intérieure.")
    assert not install("Paumelles à visser, fixées en feuillure.")
    assert not install("Posés en tableau contre le voile béton.", heading="6.2 Coffres de volets")


def test_another_lot_s_list_of_parts_is_not_this_lot_s() -> None:
    reqs = _extract(
        "Répartition des fournitures :\n\n"
        "- Le lot cloisons et portes intérieures :\n"
        "- fournit les cylindres définitifs de l'opération ;\n"
        "- Le présent lot :\n"
        "- fournit des cylindres provisoires pour les portes d'entrée.",
        heading="5.3 Quincaillerie",
    )
    assert _values(reqs, F.HARDWARE) == {"cylindres provisoires"}


def test_a_text_s_number_split_by_a_space_is_whole() -> None:
    reqs = _extract("Décret n° 72 418 du 12 mai 1972 relatif aux portes.")
    assert _values(reqs, F.REGULATION) == {"Décret n° 72 418 du 12 mai 1972"}


def test_a_blind_s_cloth_and_its_box_with_what_prices_them() -> None:
    def blinds(body: str) -> set[str]:
        return _values(_extract(body, heading="7.1 Stores extérieurs"), F.SHUTTERS)

    assert "Toile micro-perforée en polyester et fibre de verre" in blinds(
        "Toile micro-perforée en polyester et fibre de verre, coloris au choix."
    )
    assert "toile acrylique enduite" in blinds("Store banne à toile acrylique enduite.")
    assert "Coffre rond en aluminium extrudé de 110 mm" in blinds(
        "Coffre rond en aluminium extrudé de 110 mm, joues moulées."
    )
    assert not any("oile" in v for v in blinds("Toile de verre à peindre sur les murs du hall."))


def test_a_cloth_keeps_its_opacity_and_its_make_beside_it() -> None:
    def blinds(body: str) -> set[str]:
        return _values(_extract(body, heading="7.1 Stores intérieurs"), F.SHUTTERS)

    assert "Toile en polyester enduit, semi-occultante" in blinds(
        "Toile en polyester enduit, semi-occultante."
    )
    assert blinds("Toile de 350 g/m², par exemple toile de type Soltis 86.") >= {
        "Toile de 350 g/m2",
        "toile de type Soltis 86",
    }
    assert not any("oile" in v for v in blinds("Moustiquaire, toile en fibre de verre enduite."))


def test_a_text_s_number_never_takes_the_next_figure() -> None:
    reqs = _extract("Décret n° 2019-321 15 avril 2019, arrêté du 3 juin 2020 relatif aux portes.")
    values = _values(reqs, F.REGULATION)
    assert not any("2019-321" in v and "2020" in v for v in values)


def test_a_cloth_of_a_plain_type_keeps_its_material() -> None:
    reqs = _extract("Toile du type tissu technique en fibre de verre et PVC.", heading="7.1 Stores")
    assert "Toile du type tissu technique en fibre de verre et PVC" in _values(reqs, F.SHUTTERS)


def test_a_lock_or_access_device_maker_is_no_profile_system() -> None:
    reqs = _extract("Cylindres européens de type Alpha 30 ou équivalent.", "3.2 Portes")
    assert not _values(reqs, F.PROFILE_SYSTEM)
    reqs = _extract("Contrôle d'accès par lecteur de type Beta Pro ou équivalent.", "3.2 Portes")
    assert not _values(reqs, F.PROFILE_SYSTEM)
    reqs = _extract("Profilés de type Gamma 70 ou équivalent.")
    assert _values(reqs, F.PROFILE_SYSTEM)


@pytest.mark.parametrize(
    "body",
    [
        "La visserie de quincaillerie sera en acier inoxydable.",
        "Vis de réglage en inox, ou acier zingué pour les pattes.",
    ],
)
def test_screws_are_no_hardware_part(body: str) -> None:
    # screws are the fitter's supplies, not a part an estimator prices (train: 5 of 31)
    assert not _values(_extract(body, "3.2 Portes"), F.HARDWARE)
