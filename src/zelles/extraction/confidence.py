"""How often each rule's values were right, measured on the public train tenders.

The recap shows a rule's values in its cells only when the rule is right often
enough. The values of a rule right less often than ``recap_check_below`` are
offered as lines to check instead: still one click away, but no longer mixed with
the lines an estimator can paste as they are.

The record is written by ``zelles eval corpus/train --rule-table``: strict counts
on the train tenders only, never on validation or test, so a held-out score stays
blind to it. Refresh it when the rules change.

A rule is named by its rank among its field's rules ("installation.7"), so a rule
inserted before it renames it. Each record also carries a print of the pattern it
was measured with, and follows that pattern to the rule's new name.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping
from functools import cache
from pathlib import Path

from pydantic import BaseModel

from zelles.extraction.rules import RULES, Rule

RULE_TABLE = Path(__file__).with_name("rule_record.json")
MIN_SUPPORT = 5
"""A rule is judged once it gave this many values; until then they stay in the cells."""


class RuleRecord(BaseModel, frozen=True):
    """The values one rule gave on the train tenders, and how many the keys hold."""

    predicted: int
    correct: int
    pattern: str | None = None
    """The print of the rule's pattern (``rule_print``) when the counts were matched to it."""

    @property
    def precision(self) -> float:
        return self.correct / self.predicted if self.predicted else 0.0

    def note(self) -> str:
        return f"its rule was right {self.correct} times in {self.predicted} on public tenders"


def rule_print(rule: Rule) -> str:
    """A short print of the field and pattern a rule reads, whatever its rank among them."""
    source = f"{rule.field.value}:{int(rule.pattern.flags)}:{rule.pattern.pattern}"
    return hashlib.sha256(source.encode("utf-8")).hexdigest()[:12]


def follow(records: Mapping[str, RuleRecord], rules: Iterable[Rule]) -> dict[str, RuleRecord]:
    """Each record under the name its rule has now: the rule whose pattern it was measured on.

    A record whose pattern no rule reads any more (a rule edited since) keeps its name,
    unless a rule of its field moved: its rule may have moved too, so it judges no rule.
    """
    named = {rule_print(rule): rule.name for rule in rules}
    placed: dict[str, RuleRecord] = {}
    moved: set[str] = set()
    for name, record in records.items():
        now = named.get(record.pattern) if record.pattern else None
        if now is not None:
            placed[now] = record
            if now != name:
                moved.add(name.partition(".")[0])
    for name, record in records.items():
        lost = not record.pattern or record.pattern not in named
        if lost and name not in placed and name.partition(".")[0] not in moved:
            placed[name] = record
    return placed


@cache
def rule_records(path: Path = RULE_TABLE) -> dict[str, RuleRecord]:
    """The record of every rule that gave a value on the train tenders, by rule name."""
    data = json.loads(path.read_text(encoding="utf-8"))
    records = {name: RuleRecord.model_validate(counts) for name, counts in data["rules"].items()}
    return follow(records, RULES)


TABLE_DESCRIPTION = (
    "Strict counts per rule on the public train tenders: the values each rule gave, and how "
    "many the answer keys hold. Written by `zelles eval corpus/train --rule-table`; never "
    "from validation or test tenders."
)


def rule_table(records: Mapping[str, RuleRecord], **provenance: object) -> dict[str, object]:
    """The record as written to disk: where it was measured, then each rule's counts."""
    return {
        "description": TABLE_DESCRIPTION,
        **provenance,
        "rules": {
            name: record.model_dump(exclude_none=True) for name, record in sorted(records.items())
        },
    }


def rules_to_check(
    below: float,
    records: Mapping[str, RuleRecord] | None = None,
    *,
    min_support: int = MIN_SUPPORT,
) -> dict[str, RuleRecord]:
    """The rules right less often than ``below``, judged on at least ``min_support`` values."""
    table = rule_records() if records is None else records
    return {
        name: record
        for name, record in table.items()
        if record.predicted >= min_support and record.precision < below
    }
