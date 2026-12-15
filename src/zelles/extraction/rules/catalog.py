"""Every rule, named after its field and its rank among that field's rules."""

from __future__ import annotations

from collections import Counter
from dataclasses import fields, replace
from typing import Any

from zelles.domain.spec import SpecField
from zelles.extraction.rules import (
    codes,
    frame,
    glazing,
    hardware,
    installation,
    performance,
    shutters,
)
from zelles.extraction.rules.base import Rule, tolerant

# The regexes of a rule: each also matches a word written without its accents.
_REGEXES = tuple(
    f.name for f in fields(Rule) if f.name == "pattern" or f.name.endswith(("requires", "excludes"))
)


def _named(rules: list[Rule]) -> list[Rule]:
    """Name each rule after its field and its rank among that field's rules ("hardware.3").

    Every value carries the name of the rule that found it, so an evaluation can count
    the hits and extras of each rule and find the ones that add more noise than values.
    A name is stable until a rule is inserted before it for the same field, so a new rule
    goes at the end of its field's rules. The rule record follows a rule that moved by the
    print of its pattern (``confidence.follow``), unless the rule was also edited since.
    """
    seen: Counter[SpecField] = Counter()
    named: list[Rule] = []
    for rule in rules:
        seen[rule.field] += 1
        regexes: dict[str, Any] = {
            n: tolerant(r) for n in _REGEXES if (r := getattr(rule, n)) is not None
        }
        named.append(replace(rule, name=f"{rule.field.value}.{seen[rule.field]}", **regexes))
    return named


# Each field's rules live in one family, so the order of the families changes no name.
FAMILIES: dict[str, list[Rule]] = {
    "performance": performance.RULES,
    "glazing": glazing.RULES,
    "frame": frame.RULES,
    "hardware": hardware.RULES,
    "shutters": shutters.RULES,
    "installation": installation.RULES,
    "codes": codes.RULES,
}

RULES = _named([rule for rules in FAMILIES.values() for rule in rules])
