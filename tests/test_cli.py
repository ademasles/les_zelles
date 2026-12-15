"""The command line: results go where the user asked, or it says why not before working."""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import pytest
from openpyxl import load_workbook
from typer.testing import CliRunner

from zelles.cli import app

CCTP = (
    "# 2 Menuiseries extérieures\n\n"
    "## 2.1 Fenêtres PVC M1\n\n"
    "Fenêtres en PVC blanc, Uw ≤ 1,3 W/m².K.\n"
)


def _run(tmp_path: Path, *args: str) -> tuple[int, str]:
    source = tmp_path / "cctp.md"
    source.write_text(CCTP, encoding="utf-8")
    env = {"ZELLES_LLM_MODEL": "none", "ZELLES_EMBEDDING_MODEL": "none", "COLUMNS": "200"}
    result = CliRunner().invoke(app, ["analyze", str(source), "--no-save", *args], env=env)
    # CI forces colour: the words of a message are split by ANSI codes
    return result.exit_code, re.sub(r"\x1b\[[0-9;]*m", "", result.output)


def test_the_recap_is_written(tmp_path: Path) -> None:
    target = tmp_path / "recap.xlsx"
    code, _ = _run(tmp_path, "--recap", str(target))
    assert code == 0
    assert load_workbook(target).sheetnames[0] == "Récap"
    code, _ = _run(tmp_path, "--recap", str(target), "--lang", "en")
    assert code == 0
    assert load_workbook(target).sheetnames[0] == "Recap"


def test_a_missing_folder_fails_before_the_analysis(tmp_path: Path) -> None:
    code, out = _run(tmp_path, "--recap", str(tmp_path / "nowhere" / "recap.xlsx"))
    assert code != 0
    assert "does not exist" in out
    assert "Frame material" not in out  # the sheet was never printed: nothing ran


def test_a_wrong_extension_fails_before_the_analysis(tmp_path: Path) -> None:
    code, out = _run(tmp_path, "--output", str(tmp_path / "sheet.pdf"))
    assert code != 0
    assert "Frame material" not in out


def test_the_estimate_counts_the_calls_and_sends_nothing(tmp_path: Path) -> None:
    pytest.importorskip("anthropic")  # the model's client is built, though never called
    code, out = _run(tmp_path, "--estimate", "-m", "anthropic:claude-haiku-5-5")
    assert code == 0
    assert re.search(r"anthropic:claude-haiku-5-5: \d+ calls, about [\d,]+ tokens of prompt", out)
    assert "Frame material" not in out  # nothing was read
    code, out = _run(tmp_path, "--estimate")
    assert code == 0 and "No model is set" in out


def test_the_dpgf_lines_go_into_the_recap(tmp_path: Path) -> None:
    from .test_dpgf import DPGF

    dpgf, target = tmp_path / "dpgf.xlsx", tmp_path / "recap.xlsx"
    dpgf.write_bytes(DPGF)
    code, out = _run(tmp_path, "--recap", str(target), "--dpgf", str(dpgf))
    assert code == 0, out
    assert "Read 5 priced lines" in out
    assert "DPGF" in load_workbook(target).sheetnames


def test_a_dpgf_without_a_recap_fails_before_the_analysis(tmp_path: Path) -> None:
    from .test_dpgf import DPGF

    dpgf = tmp_path / "dpgf.xlsx"
    dpgf.write_bytes(DPGF)
    code, out = _run(tmp_path, "--dpgf", str(dpgf))
    assert code != 0
    assert "--recap" in out
    assert "Frame material" not in out


def test_a_run_says_first_where_the_tender_text_goes() -> None:
    from zelles.cli import _say_where_text_goes, console
    from zelles.config import Settings

    with console.capture() as cloud:
        _say_where_text_goes(Settings(llm_model="anthropic:claude-sonnet-5-5"))
    assert "sent to api.anthropic.com" in cloud.get()
    with console.capture() as local:
        _say_where_text_goes(Settings(llm_model="ollama:qwen3:8b", embedding_model="none"))
    assert local.get() == ""


def test_purge_deletes_the_documents_past_an_age(tmp_path: Path) -> None:
    from datetime import UTC, datetime, timedelta

    from zelles.config import Settings
    from zelles.storage.db import DocumentRow
    from zelles.storage.workspace import Workspace

    data = tmp_path / "data"
    workspace = Workspace(Settings(data_dir=data, llm_model="none", embedding_model="none"))
    for document_id in ("0123456789abcdef", "fedcba9876543210"):
        workspace.register(document_id, f"{document_id}.pdf", "application/pdf", b"%PDF-1.4")
    with workspace.sessions.begin() as session:
        row = session.get(DocumentRow, "0123456789abcdef")
        assert row is not None
        row.created_at = datetime.now(UTC) - timedelta(days=40)
    workspace.close()
    env = {"ZELLES_LLM_MODEL": "none", "ZELLES_EMBEDDING_MODEL": "none", "COLUMNS": "200"}
    args = ["purge", "--older-than", "30", "--data-dir", str(data)]

    listed = CliRunner().invoke(app, [*args, "--dry-run"], env=env)
    assert listed.exit_code == 0, listed.output
    assert "0123456789abcdef" in listed.output and "1 document(s) to delete" in listed.output
    assert (data / "documents" / "0123456789abcdef").exists()

    done = CliRunner().invoke(app, args, env=env)
    assert done.exit_code == 0 and "1 document(s) deleted" in done.output
    assert not (data / "documents" / "0123456789abcdef").exists()
    assert (data / "documents" / "fedcba9876543210").exists()


def test_every_command_runs_as_a_module() -> None:
    # `python -m zelles.cli` builds the app when the module ends: every command must
    # be declared by then
    run = subprocess.run(
        [sys.executable, "-m", "zelles.cli", "corpus", "manifest", "--help"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert run.returncode == 0, run.stderr
