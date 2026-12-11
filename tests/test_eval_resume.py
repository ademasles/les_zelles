import re
from pathlib import Path

from typer.testing import CliRunner

from zelles.cli import app
from zelles.config import Settings
from zelles.evaluation.harness import load_sheet, run_eval, save_sheet
from zelles.pipeline import failed_groups

from .conftest import ROOT

GOLDEN = ROOT / "evals" / "golden"


def test_failed_groups_counts_failed_model_calls_only() -> None:
    warnings = ["LLM group 'colours' failed: quota", "Read the joinery lots only (lot 3)."]
    assert failed_groups(warnings) == 1
    assert failed_groups([]) == 0


async def test_resume_keeps_finished_sheets_and_reruns_failed_ones(
    settings: Settings, tmp_path: Path
) -> None:
    preds = tmp_path / "preds"
    first = await run_eval(GOLDEN, settings, save_to=preds)
    case = first.cases[0].name
    sheet = load_sheet(preds, case)
    # A finished sheet is kept as saved: emptied, it scores nothing.
    save_sheet(preds, case, sheet.model_copy(update={"requirements": []}))
    kept = await run_eval(GOLDEN, settings, save_to=preds, resume=True)
    assert kept.cases[0].predicted == 0 and kept.cases[0].failed_groups == 0
    # A sheet with a failed model call is run again and saved over.
    failed = sheet.model_copy(
        update={"requirements": [], "warnings": ["LLM group 'colours' failed: quota"]}
    )
    save_sheet(preds, case, failed)
    assert (await run_eval(GOLDEN, settings, predictions=preds)).cases[0].failed_groups == 1
    rerun = await run_eval(GOLDEN, settings, save_to=preds, resume=True)
    assert rerun.strict_f1 == first.strict_f1
    assert failed_groups(load_sheet(preds, case).warnings) == 0


def test_cli_resume_needs_a_predictions_folder() -> None:
    result = CliRunner().invoke(app, ["eval", str(GOLDEN), "--resume"], env={"COLUMNS": "200"})
    assert result.exit_code != 0
    # CI forces colour: ANSI codes split the option names
    assert "--save-predictions" in re.sub(r"\x1b\[[0-9;]*m", "", result.output)
