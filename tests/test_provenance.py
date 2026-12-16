"""Each analysis and each export says which version, rules and settings produced it."""

from __future__ import annotations

import asyncio
import io

from openpyxl import load_workbook

from zelles import __version__
from zelles.config import Settings
from zelles.exports import to_xlsx
from zelles.pipeline import analyze
from zelles.provenance import rules_fingerprint, settings_fingerprint
from zelles.recap import recap_workbook


def _properties(data: bytes) -> dict[str, str]:
    wb = load_workbook(io.BytesIO(data))
    return {prop.name: prop.value for prop in wb.custom_doc_props.props}


def test_an_analysis_and_its_workbooks_carry_the_marks(
    settings: Settings, sample_bytes: bytes
) -> None:
    analysis = asyncio.run(analyze(sample_bytes, "cctp.md", settings=settings))
    sheet = analysis.sheet
    assert sheet.app_version == __version__
    assert sheet.rules_fingerprint == rules_fingerprint()
    assert sheet.settings_fingerprint == settings_fingerprint(settings)
    for data in (to_xlsx(sheet), recap_workbook(sheet, analysis.chunks)):
        marks = _properties(data)
        assert marks["les_zelles version"] == __version__
        assert marks["Rules fingerprint"] == sheet.rules_fingerprint
        assert marks["Settings fingerprint"] == sheet.settings_fingerprint
        assert marks["Document id"] == sheet.document_id


def test_only_settings_that_change_the_reading_change_the_fingerprint(
    settings: Settings,
) -> None:
    base = settings_fingerprint(settings)
    served = settings.model_copy(
        update={"api_key": "s3cret", "log_level": "DEBUG", "labs": False, "data_dir": "/x"}
    )
    assert settings_fingerprint(served) == base
    assert settings_fingerprint(settings.model_copy(update={"ocr_enabled": True})) != base
    assert settings_fingerprint(settings.model_copy(update={"llm_model": "ollama:m"})) != base


def test_the_fingerprints_are_short_and_stable(settings: Settings) -> None:
    assert rules_fingerprint() == rules_fingerprint()
    assert len(rules_fingerprint()) == len(settings_fingerprint(settings)) == 12


def test_an_older_analysis_says_it_has_no_marks(settings: Settings, sample_bytes: bytes) -> None:
    analysis = asyncio.run(analyze(sample_bytes, "cctp.md", settings=settings))
    old = analysis.sheet.model_copy(
        update={"app_version": None, "rules_fingerprint": None, "settings_fingerprint": None}
    )
    assert _properties(to_xlsx(old))["les_zelles version"].startswith("unknown")
