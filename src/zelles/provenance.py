"""What produced an analysis: the app version, the rules and the settings that shape it.

Two analyses of the same tender give the same values only if these three match. They are
stored on each spec sheet and written into every exported workbook, so a value an estimator
questions later can be traced to the version that read it.
"""

from __future__ import annotations

import hashlib
import json
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING

from zelles import __version__

if TYPE_CHECKING:
    from openpyxl import Workbook

    from zelles.config import Settings
    from zelles.domain.spec import SpecSheet

_EXTRACTION = Path(__file__).parent / "extraction"
# The code and data that decide which values the rules read.
_RULE_FILES = ("rules/*.py", "rule_record.json", "scope.py", "merge.py", "verify.py")
# The settings that change what an analysis finds; serving, storage and secrets do not.
ANALYSIS_SETTINGS = (
    "rules_enabled",
    "joinery_focus",
    "parser",
    "ocr_enabled",
    "ocr_language",
    "chunk_max_chars",
    "llm_model",
    "llm_effort",
    "llm_reader",
    "reader_fields",
    "reader_keeps_rules",
    "ollama_num_ctx",
    "ollama_think",
    "embedding_model",
    "retrieval_top_k",
)


def _short(digest: hashlib._Hash) -> str:
    return digest.hexdigest()[:12]


@lru_cache(maxsize=1)
def rules_fingerprint() -> str:
    """A short hash of the rule files: it changes whenever a rule does."""
    digest = hashlib.sha256()
    files = sorted({path for pattern in _RULE_FILES for path in _EXTRACTION.glob(pattern)})
    for path in files:
        digest.update(path.relative_to(_EXTRACTION).as_posix().encode() + b"\0")
        digest.update(path.read_bytes() + b"\0")
    return _short(digest)


def settings_fingerprint(settings: Settings) -> str:
    """A short hash of the settings that change what an analysis finds."""
    chosen = {name: getattr(settings, name, None) for name in ANALYSIS_SETTINGS}
    text = json.dumps(chosen, sort_keys=True, default=str)
    return _short(hashlib.sha256(text.encode()))


def stamp(settings: Settings) -> dict[str, str]:
    """The three marks an analysis carries."""
    return {
        "app_version": __version__,
        "rules_fingerprint": rules_fingerprint(),
        "settings_fingerprint": settings_fingerprint(settings),
    }


def describe(sheet: SpecSheet) -> dict[str, str]:
    """The marks of an analysis as workbook properties; an older analysis says it has none."""
    unknown = "unknown (analysed before 0.2.0)"
    return {
        "les_zelles version": sheet.app_version or unknown,
        "Rules fingerprint": sheet.rules_fingerprint or unknown,
        "Settings fingerprint": sheet.settings_fingerprint or unknown,
        "Model": sheet.model,
        "Analysed at": sheet.generated_at.isoformat(timespec="seconds"),
        "Document id": sheet.document_id,
    }


def mark_workbook(wb: Workbook, sheet: SpecSheet | None) -> None:
    """Write the marks into the workbook's custom properties (File > Info > Properties)."""
    from openpyxl.packaging.custom import StringProperty  # noqa: PLC0415

    marks = describe(sheet) if sheet is not None else {"les_zelles version": __version__}
    marks["Exported with"] = f"les_zelles {__version__}"
    for name, value in marks.items():
        wb.custom_doc_props.append(StringProperty(name=name, value=value))
