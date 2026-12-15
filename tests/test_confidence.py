"""Rules judged by their record on the train tenders: the recap offers the weak ones to check."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from typer.testing import CliRunner

from zelles.cli import app
from zelles.config import get_settings
from zelles.domain.spec import SpecField
from zelles.extraction.confidence import (
    RULE_TABLE,
    RuleRecord,
    follow,
    rule_print,
    rule_records,
    rules_to_check,
)
from zelles.extraction.rules import RULES, Rule

from .conftest import ROOT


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


def _rules(*patterns: str) -> list[Rule]:
    return [
        Rule(SpecField.INSTALLATION, re.compile(p), name=f"installation.{n}")
        for n, p in enumerate(patterns, 1)
    ]


def test_a_record_follows_its_rule_to_its_new_rank() -> None:
    before = _rules("alpha", "beta", "gamma")
    records = {
        r.name: RuleRecord(predicted=10, correct=n, pattern=rule_print(r))
        for n, r in enumerate(before)
    }
    # a rule inserted first: each record follows its pattern one rank down
    inserted = _rules("new", "alpha", "beta", "gamma")
    assert {n: r.correct for n, r in follow(records, inserted).items()} == {
        "installation.2": 0,
        "installation.3": 1,
        "installation.4": 2,
    }
    # a rule edited in place keeps its record
    edited = _rules("alpha", "beta changed", "gamma")
    assert follow(records, edited) == records
    # edited, then moved: nothing tells where its rule went, so it judges none
    both = _rules("new", "alpha", "beta changed", "gamma")
    assert {n: r.correct for n, r in follow(records, both).items()} == {
        "installation.2": 0,
        "installation.4": 2,
    }
    # a record with no print keeps its name
    bare = {"installation.1": RuleRecord(predicted=10, correct=4)}
    assert follow(bare, inserted) == bare


def test_every_entry_of_the_shipped_record_judges_a_rule() -> None:
    data = json.loads(RULE_TABLE.read_text(encoding="utf-8"))["rules"]
    assert all(entry.get("pattern") for entry in data.values())
    # a rule inserted before others of its field, after one of them was edited, loses
    # that one's record: add new rules at the end of their field's rules
    assert len(rule_records()) == len(data)


def test_eval_writes_the_rule_record_on_a_train_set_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ZELLES_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("ZELLES_OCR_ENABLED", "false")
    get_settings.cache_clear()
    golden, out = str(ROOT / "evals/golden"), tmp_path / "record.json"
    result = CliRunner().invoke(app, ["eval", golden, "--rule-table", str(out)])
    assert result.exit_code == 0, result.output
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["cases"] == 1 and data["scorer_version"]
    written = rule_records(out)
    assert written and all(r.correct <= r.predicted for r in written.values())
    assert all(r.pattern for r in written.values())
    blind = CliRunner().invoke(app, ["eval", golden, "--blind", "--rule-table", str(out)])
    get_settings.cache_clear()
    assert blind.exit_code != 0
    # CI forces colour: ANSI codes split the option names
    assert "--rule-table" in re.sub(r"\x1b\[[0-9;]*m", "", blind.output)
