from __future__ import annotations

import pytest

from zelles.domain.qualifiers import Qualifier, label_kinds, qualifier
from zelles.domain.spec import Citation, Requirement, SpecField

F = SpecField


def _req(field: SpecField, value: str, quote: str) -> Requirement:
    return Requirement(field=field, value=value, citation=Citation(chunk_id="c", quote=quote))


@pytest.mark.parametrize(
    ("field", "value", "quote", "said", "kinds"),
    [
        (
            F.UW,
            "Uw ≤ 1,7 W/m2.K",
            "- menuiseries hors portes : Uw ≤ 1,7 W/m2.K",
            Qualifier("menuiseries hors portes", binds=True),
            (set(), {"door"}),
        ),
        (
            F.UW,
            "Uw ≤ 2,1 W/m2.K",
            "- portes d'accès : Uw ≤ 2,1 W/m2.K",
            Qualifier("portes d'accès", binds=True),
            ({"door"}, set()),
        ),
        (
            F.AEV,
            "A*4 E*9A V*A2",
            "- Fenêtres Uw ≤ 1,5 W/m2.K, classement A*4 - E*9A - V*A2",
            Qualifier("Fenêtres", binds=True),
            ({"window"}, set()),
        ),
        (
            F.AEV,
            "A*4 E*7A V*A2",
            "• Portes-fenêtres : classement A*4 - E*7A - V*A2",
            Qualifier("Portes-fenêtres", binds=True),
            ({"french_window"}, set()),
        ),
        (
            F.SAFETY_GLAZING,
            "Vitrage feuilleté 44.2",
            "Vitrage feuilleté 44.2 pour les portes d'accès et leurs impostes jusqu'à 1,20 m du sol.",
            Qualifier(
                "pour les portes d'accès et leurs impostes jusqu'à 1,20 m du sol", binds=False
            ),
            (set(), set()),
        ),
        (F.AEV, "A*2 E*5B V*A1", "- Classement AEV : A*2 E*5B V*A1", None, (set(), set())),
        (F.UW, "Uw ≤ 1,9 W/m2.K", "- Uw : ≤ 1,9 W/m2.K", None, (set(), set())),
        (
            F.OPENING_TYPE,
            "oscillo-battantes",
            "- Fenêtres oscillo-battantes en aluminium.",
            None,
            (set(), set()),
        ),
        (F.UW, "Uw ≤ 1,4 W/m2.K", "Les fenêtres auront un Uw ≤ 1,4 W/m2.K.", None, (set(), set())),
        (F.ACOUSTIC, "RA,tr ≥ 33 dB", "- Niveau d'isolement : RA,tr ≥ 33 dB", None, (set(), set())),
    ],
)
def test_a_value_says_what_it_is_for_as_its_line_does(
    field: SpecField,
    value: str,
    quote: str,
    said: Qualifier | None,
    kinds: tuple[set[str], set[str]],
) -> None:
    req = _req(field, value, quote)
    assert qualifier(req) == said
    assert label_kinds(req) == kinds
