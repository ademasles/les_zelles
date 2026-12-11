from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest
from typer.testing import CliRunner

from zelles.cli import app
from zelles.evaluation.compare import compare
from zelles.evaluation.harness import CaseReport, EvalReport, RunManifest, bootstrap_f1


def _case(name: str, predicted: int, expected: int, correct: int) -> CaseReport:
    p, r = correct / predicted, correct / expected
    f1 = 2 * p * r / (p + r)
    return CaseReport(
        name=name,
        predicted=predicted,
        expected=expected,
        true_positives=correct,
        correct_predictions=correct,
        strict_true_positives=correct,
        strict_correct_predictions=correct,
        precision=p,
        recall=r,
        f1=f1,
        strict_precision=p,
        strict_recall=r,
        strict_f1=f1,
        grounded_rate=1.0,
        cost_usd=0.0,
        seconds=0.0,
    )


def _report(cases: list[CaseReport], keys: str = "abc") -> EvalReport:
    manifest = RunManifest(
        scorer_version="5",
        package_version="0",
        git_commit=None,
        keys_sha256=keys,
        cases=len(cases),
        model="rules",
        embedding_model="none",
        started_at=datetime(2026, 12, 11, tzinfo=UTC),
    )
    return EvalReport(
        model="rules",
        manifest=manifest,
        cases=cases,
        precision=0.0,
        recall=0.0,
        f1=0.0,
        f1_ci=(0.0, 0.0),
        strict_precision=0.0,
        strict_recall=0.0,
        strict_f1=0.0,
        strict_f1_ci=(0.0, 0.0),
        misses=[],
    )


# Tenders of very different difficulty; the new run finds 3 more values in each.
HARD = [(40, 40, 8), (30, 30, 24), (50, 50, 15), (20, 20, 18), (60, 60, 30), (25, 25, 5)]


def test_paired_interval_sees_a_gain_the_scores_alone_cannot() -> None:
    base = [_case(f"case {i}", p, e, c) for i, (p, e, c) in enumerate(HARD, 1)]
    new = [_case(f"case {i}", p, e, c + 3) for i, (p, e, c) in enumerate(HARD, 1)]
    result = compare(_report(base), _report(new))
    low, high = result.strict.ci
    assert result.cases == 6 and result.strict.up == 6 and result.strict.down == 0
    assert 0 < low < result.strict.delta < high
    # Each run's own interval is far wider than the gain: unpaired, it is noise.
    base_low, base_high = bootstrap_f1(base, strict=True)
    assert base_high - base_low > 3 * (high - low)


def test_compare_refuses_reports_on_other_keys_or_cases() -> None:
    base = [_case("case 1", 10, 10, 5), _case("case 2", 10, 10, 6)]
    with pytest.raises(ValueError, match="different keys"):
        compare(_report(base, keys="abc"), _report(base, keys="xyz"))
    with pytest.raises(ValueError, match="same cases"):
        compare(_report(base), _report(base[:1]))


def test_cli_compare_prints_the_delta(tmp_path: Path) -> None:
    base = [_case(f"case {i}", p, e, c) for i, (p, e, c) in enumerate(HARD, 1)]
    new = [_case(f"case {i}", p, e, c + 3) for i, (p, e, c) in enumerate(HARD, 1)]
    (tmp_path / "base.json").write_text(_report(base).model_dump_json(), encoding="utf-8")
    (tmp_path / "new.json").write_text(_report(new).model_dump_json(), encoding="utf-8")
    (tmp_path / "bad.json").write_text("{}", encoding="utf-8")
    runner = CliRunner()
    result = runner.invoke(
        app, ["compare", str(tmp_path / "base.json"), str(tmp_path / "new.json")]
    )
    assert result.exit_code == 0, result.output
    assert "6 cases" in result.output and "up 6, down 0" in result.output
    assert "strict F1 0.444 -> 0.524: +0.080" in result.output
    bad = runner.invoke(app, ["compare", str(tmp_path / "bad.json"), str(tmp_path / "new.json")])
    assert bad.exit_code != 0
