"""The CI licence check: which declared licences pass and which fail."""

from __future__ import annotations

import importlib.util
from email.message import Message
from pathlib import Path
from types import ModuleType

import pytest

SCRIPT = Path(__file__).parents[1] / ".github" / "scripts" / "check_licences.py"


@pytest.fixture(scope="module")
def check() -> ModuleType:
    spec = importlib.util.spec_from_file_location("check_licences", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FakeDist:
    def __init__(self, name: str, **fields: str | list[str]) -> None:
        self.version = "1.0"
        self.metadata = Message()
        self.metadata["Name"] = name
        for key, value in fields.items():
            for item in value if isinstance(value, list) else [value]:
                self.metadata[key.replace("_", "-")] = item


def test_permissive_expression_passes(check: ModuleType) -> None:
    dist = FakeDist("numpy", License_Expression="BSD-3-Clause AND 0BSD AND MIT")
    assert check.problems([dist]) == []


def test_copyleft_fails(check: ModuleType) -> None:
    dist = FakeDist("somelib", License_Expression="GPL-3.0-or-later")
    assert check.problems([dist]) == ["somelib 1.0: GPL-3.0-or-later"]


def test_one_allowed_choice_is_enough(check: ModuleType) -> None:
    dist = FakeDist("dual", License_Expression="GPL-2.0-only OR MIT")
    assert check.problems([dist]) == []


def test_classifier_is_read(check: ModuleType) -> None:
    dist = FakeDist("old", Classifier=["License :: OSI Approved :: MIT License"])
    assert check.problems([dist]) == []


def test_missing_licence_fails(check: ModuleType) -> None:
    assert check.problems([FakeDist("bare")]) == ["bare 1.0: no licence in its metadata"]


def test_reviewed_entry_holds_only_for_the_text_reviewed(check: ModuleType) -> None:
    same = FakeDist("pypdfium2", License="BSD-3-Clause, Apache-2.0, dependency licenses")
    changed = FakeDist("pypdfium2", License="GPL-3.0")
    assert check.problems([same]) == []
    assert check.problems([changed]) == ["pypdfium2 1.0: GPL-3.0"]
