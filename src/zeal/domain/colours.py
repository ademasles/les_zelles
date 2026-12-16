"""What a colour value says, whatever words the text gives it."""

from __future__ import annotations

import re

# A colour left to a choice, in whatever words: what comes before the choice, then the
# choice ("Teinte RAL suivant choix de l'architecte").
_CHOICE = re.compile(
    r"^(?:teintes?|coloris|couleurs?)\b(?P<before>.*?)\b(?:aux?|suivant|selon|et)\s+"
    r"(?:le\s+)?(?P<choice>choix\s.+)$",
    re.IGNORECASE,
)
# The range the colour is chosen in, which leaves the chooser the same: "… dans toute la
# gamme du fabricant", "… dans le nuancier RAL".
_RANGE = re.compile(r"\s+dans\s+(?:toute\s+)?(?:la\s+gamme|le\s+nuancier)\b.*$", re.IGNORECASE)


def colour_said(value: str) -> str:
    """What a colour value says, in one wording when it is left to a choice:
    "Teinte RAL suivant choix de l'architecte" and "couleur RAL au choix de l'architecte
    dans la gamme du fabricant" both say "RAL choix de l'architecte"; any other value is
    itself."""
    choice = _CHOICE.match(" ".join(value.split()))
    if choice is None:
        return value
    # "teinte RAL ou autres selon le choix de ...": the RAL range is no more than an example
    ral = re.search(r"\bRAL\b(?!\s+ou\s+autres?)", choice["before"], re.IGNORECASE)
    return f"{'RAL ' if ral else ''}{_RANGE.sub('', choice['choice'])}"
