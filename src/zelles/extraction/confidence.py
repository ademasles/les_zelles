"""How often each rule's values were right, measured on the public train tenders.

The recap shows a rule's values in its cells only when the rule is right often
enough. The values of a rule right less often than ``recap_check_below`` are
offered as lines to check instead: still one click away, but no longer mixed with
the lines an estimator can paste as they are.

The record is written by ``zelles eval corpus/train --rule-table``: strict counts
on the train tenders only, never on validation or test, so a held-out score stays
blind to it. Refresh it when the rules change.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from functools import cache
from pathlib import Path

from pydantic import BaseModel

RULE_TABLE = Path(__file__).with_name("rule_record.json")
MIN_SUPPORT = 5
"""A rule is judged once it gave this many values; until then they stay in the cells."""


class RuleRecord(BaseModel, frozen=True):
    """The values one rule gave on the train tenders, and how many the keys hold."""

    predicted: int
    correct: int

    @property
    def precision(self) -> float:
        return self.correct / self.predicted if self.predicted else 0.0

    def note(self) -> str:
        return f"its rule was right {self.correct} times in {self.predicted} on public tenders"


@cache
def rule_records(path: Path = RULE_TABLE) -> dict[str, RuleRecord]:
    """The record of every rule that gave a value on the train tenders, by rule id."""
    data = json.loads(path.read_text(encoding="utf-8"))
    return {name: RuleRecord.model_validate(counts) for name, counts in data["rules"].items()}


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
        "rules": {name: record.model_dump() for name, record in sorted(records.items())},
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
