from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path

import pytest

from zelles.config import Settings, get_settings

ROOT = Path(__file__).resolve().parent.parent
SAMPLE = ROOT / "evals" / "golden" / "residence_tilleuls" / "cctp.md"

_LATIN1 = {"≤": "<=", "≥": ">=", "œ": "oe", "Œ": "OE", "²": "2", "³": "3", "’": "'"}


@pytest.fixture(autouse=True)
def _no_local_settings(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Tests never read the developer's .env or ZELLES_ variables: a model or reader set
    there would change what a test runs, and a real model can take minutes."""
    monkeypatch.setitem(Settings.model_config, "env_file", None)
    for name in [n for n in os.environ if n.startswith("ZELLES_")]:
        monkeypatch.delenv(name)
    # Starlette's test client calls the app as "testserver".
    monkeypatch.setenv("ZELLES_ALLOWED_HOSTS", '["testserver"]')
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def sample_text() -> str:
    return SAMPLE.read_text(encoding="utf-8")


@pytest.fixture
def sample_bytes() -> bytes:
    return SAMPLE.read_bytes()


SERVER_KEY = "test-server-key"
SIGNED_IN = {"X-API-Key": SERVER_KEY}


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        data_dir=tmp_path / "data",
        llm_model="none",
        embedding_model="none",
        ocr_enabled=False,
        labs=True,  # the tests cover every feature; test_labs.py covers the default
        api_key=SERVER_KEY,  # sign-in is always on; test_accounts.py covers the first admin
    )


@pytest.fixture
def sample_pdf(sample_text: str) -> bytes:
    """The sample CCTP rendered as a real PDF (core font, so Latin-1 only)."""
    from fpdf import FPDF

    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()
    pdf.set_font("Helvetica", size=10)
    for raw in sample_text.splitlines():
        line = raw
        for old, new in _LATIN1.items():
            line = line.replace(old, new)
        if not line.strip():
            pdf.ln(4)
            continue
        pdf.multi_cell(
            0, 5, line.encode("latin-1", "replace").decode("latin-1"), new_x="LMARGIN", new_y="NEXT"
        )
    return bytes(pdf.output())
