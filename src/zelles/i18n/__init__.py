"""The two languages the app speaks: French for the estimator, English for the code.

The code writes its texts in English. What an estimator reads (the recap workbook, the
web app, their notes, questions and progress messages) is looked up in a catalogue when
it is shown in French. A text the catalogue does not hold is shown as written: a tender's
own words, a company form's rows.
"""

from __future__ import annotations

import re
from functools import cache
from typing import Literal, get_args

from zelles.i18n.fr import COMPOSED, FRENCH

Lang = Literal["fr", "en"]
LANGS: tuple[Lang, ...] = get_args(Lang)
# What joins two clauses or leads to a list: French sets a non-breaking space before it.
NBSP = "\u00a0"
COLON: dict[Lang, str] = {"en": ": ", "fr": f"{NBSP}: "}
SEMICOLON: dict[Lang, str] = {"en": "; ", "fr": f"{NBSP}; "}

_SLOT = re.compile(r"\{(\w+)\}")


def tr(text: str, lang: Lang, /, context: str | None = None, **values: object) -> str:
    """``text`` in ``lang``, its ``{name}`` slots filled with ``values``: ``tr("{n} items",
    "fr", n=3)`` is "3 ouvrages". ``context`` tells apart two meanings of one English text,
    as a gettext context does: the "Row" of a form is a "Rubrique", a DPGF's a "Ligne"."""
    said = text
    if lang == "fr":
        said = (FRENCH.get(f"{context}|{text}") if context else None) or FRENCH.get(text, text)
    return said.format(**values) if values else said


def reword(text: str, lang: Lang) -> str:
    """A text the code composed from a catalogue template, in ``lang``: a progress message
    ("Indexing 52 passages"), a note ("its rule was right 3 times in 10 on public
    tenders"). Its values stay as written, unless they are such texts themselves."""
    if lang == "en" or not text:
        return text
    if text in FRENCH:
        return FRENCH[text]
    for pattern, template in _templates():
        if m := pattern.fullmatch(text):
            values = {k: _number(reword(v, lang)) for k, v in m.groupdict().items()}
            return FRENCH[template].format(**values)
    return text


# A number as the code writes it in English, alone in a value: "31,200", "0.12", "<= 1.4",
# "84%".
_EN_NUMBER = re.compile(r"((?:[<>]=?|=)\s?)?(\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d+))?(%)?")


def _number(value: str) -> str:
    """A number the code wrote, as French writes it: "31 200", "≤ 1,4". A value with words
    around its number is left as written: it may be the tender's ("1.20 x 1.40")."""
    m = _EN_NUMBER.fullmatch(value)
    if not m:
        return value
    sign, whole, decimals, percent = m.groups()
    sign = (sign or "").replace("<=", "≤").replace(">=", "≥")
    whole = whole.replace(",", NBSP)
    fraction = f",{decimals}" if decimals else ""
    return f"{sign}{whole}{fraction}{'' if percent is None else NBSP + '%'}"


def reword_note(text: str | None, lang: Lang) -> str:
    """A line's note in ``lang``: the reasons it is offered to check, joined by "; "."""
    if not text:
        return ""
    if lang == "en":
        return text
    return SEMICOLON[lang].join(reword(part, lang) for part in text.split("; "))


@cache
def _templates() -> list[tuple[re.Pattern[str], str]]:
    """Each catalogue text with slots, as a pattern that reads its values back: the one
    with the most words of its own first, so "{n} lines to check" is not read as "{x}"."""
    found = []
    for template in COMPOSED:
        parts = _SLOT.split(template)
        pattern = "".join(
            re.escape(part) if i % 2 == 0 else f"(?P<{part}>.+?)" for i, part in enumerate(parts)
        )
        found.append((len("".join(parts[::2])), re.compile(pattern, re.DOTALL), template))
    found.sort(key=lambda f: (-f[0], f[2]))
    return [(pattern, template) for _, pattern, template in found]
