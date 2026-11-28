"""What a free-text value is about, so a recap form can split one field over several rows.

An installation clause may say how the frame is fitted, what it is sealed with, or
which sills and pre-frames go with it; a form often has a row for each. A value's
topic is the one whose word comes first in it: "calfeutrement entre précadre et
dormant" is about sealing, "précadres fixés par pattes" about pre-frames.
"""

from __future__ import annotations

import re

from zelles.domain.spec import SpecField

_I = re.IGNORECASE

TOPICS: dict[SpecField, dict[str, re.Pattern[str]]] = {
    SpecField.INSTALLATION: {
        "removal": re.compile(r"\bdépos[eé]|\bremplacement", _I),
        "trims": re.compile(
            r"couvre-?joints?|\bbavettes?|\btablettes?|\bappuis?\b|\bhabillages?|\bprofils?\s+de\s+finition",
            _I,
        ),
        "preframes": re.compile(r"\bpré-?cadres?|\btapées?", _I),
        "sealing": re.compile(
            r"calfeutr|\bjoints?\b|\bmastics?|\bmousses?|\bbandes?\b|compriband|\bmembranes?|"
            r"étanchéité",
            _I,
        ),
        "fixings": re.compile(
            r"\bpatt?es?\b|\bfixations?|\bchevilles?|\bscellements?|\béquerres?|\bcornières?|"
            r"\bclous\b|\bvis\b",
            _I,
        ),
        "fitting": re.compile(
            r"\bapplique|\btunnel|\bfeuillures?|\bau\s+nu\b|\bITE\b|\bisolation|\btableaux?\b|"
            r"\brénovation|existant",
            _I,
        ),
    },
}


def topic_of(field: SpecField, value: str) -> str | None:
    """The topic of a value, or None for a field without topics or a value that names none."""
    topics = TOPICS.get(field)
    if not topics:
        return None
    found = [(m.start(), name) for name, p in topics.items() if (m := p.search(value))]
    return min(found)[1] if found else None


def known_topics(fields: tuple[SpecField, ...]) -> set[str]:
    return {name for field in fields for name in TOPICS.get(field, {})}
