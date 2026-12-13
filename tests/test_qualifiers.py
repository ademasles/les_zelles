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
