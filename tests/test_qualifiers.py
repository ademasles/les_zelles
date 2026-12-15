from __future__ import annotations

import pytest

from zelles.domain.qualifiers import Qualifier, label, line_kinds, qualifiers
from zelles.domain.spec import Citation, Requirement, SpecField

F = SpecField


def _req(field: SpecField, value: str, quote: str, *also: str) -> Requirement:
    return Requirement(
        field=field,
        value=value,
        citation=Citation(chunk_id="c", quote=quote),
        also_quoted=list(also),
    )


@pytest.mark.parametrize(
    ("field", "value", "quote", "said", "kinds"),
    [
        (
            F.UW,
            "Uw ≤ 1,7 W/m2.K",
            "- menuiseries hors portes : Uw ≤ 1,7 W/m2.K",
            Qualifier("menuiseries hors portes", binds=True),
            [("menuiseries hors portes", set(), {"door"})],
        ),
        (
            F.UW,
            "Uw ≤ 2,1 W/m2.K",
            "- portes d'accès : Uw ≤ 2,1 W/m2.K",
            Qualifier("portes d'accès", binds=True),
            [("portes d'accès", {"door"}, set())],
        ),
        (
            F.AEV,
            "A*4 E*9A V*A2",
            "- Fenêtres Uw ≤ 1,5 W/m2.K, classement A*4 - E*9A - V*A2",
            Qualifier("Fenêtres", binds=True),
            [("Fenêtres", {"window"}, set())],
        ),
        (
            F.AEV,
            "A*4 E*7A V*A2",
            "• Portes-fenêtres : classement A*4 - E*7A - V*A2",
            Qualifier("Portes-fenêtres", binds=True),
            [("Portes-fenêtres", {"french_window"}, set())],
        ),
        (
            F.UW,
            "Uw ≤ 1,8 W/m2.K",
            "- Portes pare-flamme ou coupe-feu Uw ≤ 1,8 W/m2.K, classement A*4",
            Qualifier("Portes pare-flamme ou coupe-feu", binds=True),
            [("Portes pare-flamme ou coupe-feu", {"fire_door"}, set())],
        ),
        (
            F.SAFETY_GLAZING,
            "Vitrage feuilleté 44.2",
            "Vitrage feuilleté 44.2 pour les portes d'accès et leurs impostes jusqu'à 1,20 m du sol.",
            Qualifier(
                "pour les portes d'accès et leurs impostes jusqu'à 1,20 m du sol", binds=False
            ),
            [],
        ),
        (
            F.FIRE_RATING,
            "EI 60",
            "Blocs-portes EI 60 pour les locaux techniques (chaufferie, etc.) du sous-sol.",
            Qualifier("pour les locaux techniques", binds=False),
            [],
        ),
        (
            F.SAFETY_GLAZING,
            "Vitrage feuilleté 44.2",
            "Vitrage feuilleté 44.2 pour le choix de la pression du vent sur les façades.",
            None,
            [],
        ),
        (F.FRAME_MATERIAL, "PVC", "- Châssis : PVC blanc, Rw+Ctr ≥ 30 dB", None, []),
        (F.AEV, "A*2 E*5B V*A1", "- Classement AEV : A*2 E*5B V*A1", None, []),
        (F.UW, "Uw ≤ 1,9 W/m2.K", "- Uw : ≤ 1,9 W/m2.K", None, []),
        (
            F.OPENING_TYPE,
            "oscillo-battantes",
            "- Fenêtres oscillo-battantes en aluminium.",
            None,
            [],
        ),
        (F.UW, "Uw ≤ 1,4 W/m2.K", "Les fenêtres auront un Uw ≤ 1,4 W/m2.K.", None, []),
        (F.ACOUSTIC, "RA,tr ≥ 33 dB", "- Niveau d'isolement : RA,tr ≥ 33 dB", None, []),
        # what a value is for, said before it in its sentence
        (
            F.SAFETY_GLAZING,
            "feuilleté 2 faces",
            "Vitrages de sécurité pour les portes vitrées et les impostes de moins de 2,10 m"
            " de haut (feuilleté 2 faces).",
            Qualifier(
                "pour les portes vitrées et les impostes de moins de 2,10 m de haut", binds=False
            ),
            [],
        ),
        (
            F.SAFETY_GLAZING,
            "Vitrage feuilleté 44.2",
            "Pour les portes des halls, le remplissage sera un vitrage feuilleté 44.2.",
            Qualifier("pour les portes des halls", binds=False),
            [],
        ),
        (
            F.FIRE_RATING,
            "EI 30",
            "Pour les portes du local poubelles : EI 30, ferme-porte.",
            Qualifier("pour les portes du local poubelles", binds=False),
            [],
        ),
        (
            F.FRAME_MATERIAL,
            "aluminium",
            "Les châssis pour les logements seront en aluminium laqué.",
            Qualifier("pour les logements", binds=False),
            [],
        ),
        (
            F.AEV,
            "A*2 E*4B V*A2",
            "Pour les portes : A*2 E*4B V*A2, fenêtres : A*3 E*7B V*A3.",
            Qualifier("pour les portes", binds=False),
            [],
        ),
        # another kind comes between; the clause runs on to the value; it says no kind
        (
            F.AEV,
            "A*3 E*7B V*A3",
            "Pour les portes : A*2 E*4B V*A2, fenêtres : A*3 E*7B V*A3.",
            None,
            [],
        ),
        (F.FRAME_MATERIAL, "acier", "Les portes pour les locaux techniques en acier.", None, []),
        # the place said first, its brackets left out
        (
            F.SAFETY_GLAZING,
            "vitrage feuilleté 44.2",
            "Allèges pleines (1 m pour les logements, 1,10 m pour les parties communes) :"
            " vitrage feuilleté 44.2.",
            Qualifier("allèges pleines", binds=False),
            [],
        ),
        (
            F.SAFETY_GLAZING,
            "vitrage feuilleté 44.2",
            "Allèges et zones à risque en vitrage feuilleté 44.2.",
            Qualifier("allèges et zones à risque", binds=False),
            [],
        ),
        (
            F.SAFETY_GLAZING,
            "feuilleté 33.2",
            "Les parties basses des châssis seront en vitrage feuilleté 33.2.",
            Qualifier("parties basses des châssis", binds=False),
            [],
        ),
        (
            F.SAFETY_GLAZING,
            "vitrage feuilleté 55.2",
            "- Garde-corps : vitrage feuilleté 55.2",
            Qualifier("garde-corps", binds=False),
            [],
        ),
        (
            F.SAFETY_GLAZING,
            "vitrage feuilleté 44.2",
            "Pour des raisons de sécurité, impostes et allèges en vitrage feuilleté 44.2.",
            Qualifier("impostes et allèges", binds=False),
            [],
        ),
        (
            F.SAFETY_GLAZING,
            "vitrage feuilleté 44.2",
            "Le vitrage sera un vitrage feuilleté 44.2 conforme à la norme.",
            None,
            [],
        ),
        (
            F.SAFETY_GLAZING,
            "vitrage feuilleté 44.2",
            "hauteurs de 1,10 m pour les parties communes) : vitrage feuilleté 44.2.",
            None,
            [],
        ),
        (
            F.STANDARDS,
            "NF P 20-501",
            "Pour les fenêtres, les essais suivront la NF P 20-501.",
            None,
            [],
        ),
        (F.STANDARDS, "DTU 36.5", "Pose selon le DTU 36.5 pour les fenêtres.", None, []),
        (
            F.SAFETY_GLAZING,
            "Vitrage feuilleté 44.2",
            "Pour le calcul des charges, le remplissage sera un vitrage feuilleté 44.2.",
            None,
            [],
        ),
    ],
)
def test_a_value_says_what_it_is_for_as_its_line_does(
    field: SpecField,
    value: str,
    quote: str,
    said: Qualifier | None,
    kinds: list[tuple[str, set[str], set[str]]],
) -> None:
    req = _req(field, value, quote)
    assert qualifiers(req) == [said]
    assert line_kinds(req) == kinds


def test_a_value_two_lines_give_is_for_both_kinds() -> None:
    req = _req(
        F.AEV,
        "A*4 E*9A V*A2",
        "- Fenêtres : classement A*4 - E*9A - V*A2",
        "- Portes : classement A*4 - E*9A - V*A2",
    )
    assert label(req) == "Fenêtres, Portes"
    assert line_kinds(req) == [("Fenêtres", {"window"}, set()), ("Portes", {"door"}, set())]
    # a line that names no kind makes the value everyone's: no label, no binding
    req.also_quoted.append("Toutes les menuiseries : classement A*4 E*9A V*A2.")
    assert label(req) is None
    assert line_kinds(req) == []


def test_safety_glass_said_for_the_low_panes_is_labelled_so() -> None:
    glass = _req(
        F.SAFETY_GLAZING,
        "feuilleté 1 face",
        "Les vitrages en allège (jusqu'à 0,95 m) seront feuilleté 1 face.",
    )
    assert label(glass) == "en allège, jusqu'à 0,95 m" and line_kinds(glass) == []
    uw = _req(F.UW, "Uw ≤ 1,4 W/m2.K", "Les châssis à fixe en allège auront un Uw ≤ 1,4 W/m2.K.")
    assert label(uw) is None  # a zone labels safety glass only
