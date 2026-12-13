"""Rules judged by their record on the train tenders: the recap offers the weak ones to check."""

from __future__ import annotations

import json

from zelles.extraction.confidence import RULE_TABLE, RuleRecord, rule_records, rules_to_check
from zelles.extraction.rules import RULES


def test_a_rule_is_offered_to_check_below_the_threshold_once_judged() -> None:
    records = {
        "often_wrong": RuleRecord(predicted=20, correct=5),
        "fair": RuleRecord(predicted=10, correct=4),  # 0.4 is not under 0.4
        "too_few": RuleRecord(predicted=4, correct=0),  # not judged yet
    }
    assert set(rules_to_check(0.4, records)) == {"often_wrong"}
    assert set(rules_to_check(0.41, records)) == {"often_wrong", "fair"}
    assert rules_to_check(0.0, records) == {}
    assert set(rules_to_check(0.4, records, min_support=1)) == {"often_wrong", "too_few"}
    assert records["often_wrong"].note() == "its rule was right 5 times in 20 on public tenders"


def test_the_shipped_record_names_rules_of_the_engine() -> None:
    records = rule_records()
    assert records and set(records) <= {rule.name for rule in RULES}
    assert all(0 <= r.correct <= r.predicted for r in records.values())
    assert "train" in json.loads(RULE_TABLE.read_text(encoding="utf-8"))["description"]
