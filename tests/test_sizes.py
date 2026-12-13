"""Sizes of joinery, as a CCTP or a DPGF writes them, read in millimetres."""

from __future__ import annotations

import pytest

from zelles.domain.sizes import sizes_in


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
    ],
)
def test_sizes_are_read_in_millimetres(text: str, sizes: list[str]) -> None:
    assert list(sizes_in(text)) == sizes
