"""The release check: tag against version, dated changelog section."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

import pytest

SCRIPT = Path(__file__).parents[1] / ".github" / "scripts" / "release_notes.py"

CHANGELOG = """# Changelog

## [0.3.0] - unreleased

### Added
- Next thing.

## [0.2.0] - 2027-01-15

### Added
- First thing.

## [0.1.0] - 2026-11-01
- Old thing.
"""


@pytest.fixture(scope="module")
def notes() -> ModuleType:
    spec = importlib.util.spec_from_file_location("release_notes", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_dated_section_is_returned_alone(notes: ModuleType) -> None:
    assert notes.section(CHANGELOG, "0.2.0") == "### Added\n- First thing."


def test_last_section_runs_to_the_end(notes: ModuleType) -> None:
    assert notes.section(CHANGELOG, "0.1.0") == "- Old thing."


def test_unreleased_section_is_refused(notes: ModuleType) -> None:
    with pytest.raises(ValueError, match="no release date"):
        notes.section(CHANGELOG, "0.3.0")


def test_missing_section_is_refused(notes: ModuleType) -> None:
    with pytest.raises(ValueError, match="no section"):
        notes.section(CHANGELOG, "9.9.9")


def test_tag_must_match_the_project_version(notes: ModuleType) -> None:
    version = notes.project_version()
    assert notes.main(["release_notes.py", f"v{version}.1"]) == 1
