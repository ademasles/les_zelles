"""Sizes of joinery, as a CCTP or a DPGF writes them, read in millimetres."""

from __future__ import annotations

import pytest

from zelles.domain.sizes import size_matches, sizes_in


@pytest.mark.parametrize(
    ("text", "sizes"),
    [
        ("Fenêtre 1200 x 1350", ["1200 x 1350"]),
        ("Châssis 1,34 x 2,54", ["1340 x 2540"]),  # metres
        ("Porte 2.00 x ht 2.60", ["2000 x 2600"]),
        ("Baie 130x240ht", ["1300 x 2400"]),  # centimetres
        ("Fenêtre 102 / 170", ["1020 x 1700"]),
        ("Fenêtre L 600 x H 900", ["600 x 900"]),
        ("Porte 2 vantaux 93+73 x 206", ["1660 x 2060"]),  # two leaves
        ("Façade 12,40 x 3,10", ["12400 x 3100"]),
        ("Châssis 102 / 170+130", ["1020 x 3000"]),
        ("Deux baies 250/180 + 160 / 180", ["2500 x 1800", "1600 x 1800"]),
        ("Baie 420 / 215", ["4200 x 2150"]),  # centimetres, one side over 400
        ("Imposte 1200 x 350", ["1200 x 350"]),  # millimetres, one side under 400
        ("Double vitrage 4/16/4, tôle 15/10, crémone 2 x 3 points", []),
        # a stated unit is taken at its word
        ("Tube de 30 x 30 mm", []),
        ("Traverse 70 x 40 mm", []),
        ("Bloc-porte 93 x 204 cm", ["930 x 2040"]),
        ("Châssis 1,20 x 1,35 m", ["1200 x 1350"]),
        ("Fenêtre 1200 mm x 1350 mm", ["1200 x 1350"]),
        ("Baie de 2 x 3 m", ["2000 x 3000"]),
        # leaves added up in brackets
        ("Porte (800+350) x 2100 mm", ["1150 x 2100"]),
        ("Porte (93 + 73) x 206", ["1660 x 2060"]),
        # three sides make a section or a volume
        ("Cornière 100 x 100 x 10, tube 40x40x2", []),
    ],
)
def test_sizes_are_read_in_millimetres(text: str, sizes: list[str]) -> None:
    assert list(sizes_in(text)) == sizes


def test_a_size_keeps_the_words_that_give_it() -> None:
    text = "Ensemble vitré, dimensions 2,40 x 2,15 m environ."
    [(size, match)] = list(size_matches(text))
    assert size == "2400 x 2150"
    assert text[match.start() : match.end()] == "2,40 x 2,15 m"
