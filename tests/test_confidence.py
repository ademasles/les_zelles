"""Rules judged by their record on the train tenders: the recap offers the weak ones to check."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from typer.testing import CliRunner

from zelles.cli import app
from zelles.config import get_settings
from zelles.extraction.confidence import RULE_TABLE, RuleRecord, rule_records, rules_to_check
from zelles.extraction.rules import RULES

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
    blind = CliRunner().invoke(app, ["eval", golden, "--blind", "--rule-table", str(out)])
    get_settings.cache_clear()
    assert blind.exit_code != 0
    # CI forces colour: ANSI codes split the option names
    assert "--rule-table" in re.sub(r"\x1b\[[0-9;]*m", "", blind.output)
