"""The SQLite file is opened with its safety settings, and a damaged one is refused."""

from __future__ import annotations

import contextlib
import sqlite3
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from zelles.config import Settings
from zelles.storage.db import DatabaseDamagedError, check_integrity, make_engine, migrate
from zelles.storage.workspace import Workspace

ORPHAN = text(
    "INSERT INTO feedback (document_id, field, value, verdict, created_at) "
    "VALUES ('0123456789abcdef', 'uw', '1.3', 'correct', '2026-01-01')"
)


def url(tmp_path: Path) -> str:
    address = f"sqlite:///{tmp_path / 'zelles.db'}"
    migrate(address)
    return address


def test_every_connection_gets_the_safety_settings(tmp_path: Path) -> None:
    engine = make_engine(url(tmp_path))
    for _ in range(2):  # a second connection too: SQLite keeps only the journal mode
        with engine.connect() as connection:
            assert connection.execute(text("PRAGMA journal_mode")).scalar() == "wal"
            assert connection.execute(text("PRAGMA foreign_keys")).scalar() == 1
            assert connection.execute(text("PRAGMA busy_timeout")).scalar() == 5000
        engine.dispose()


def test_a_row_about_a_missing_document_is_refused(tmp_path: Path) -> None:
    engine = make_engine(url(tmp_path))
    with pytest.raises(IntegrityError), engine.begin() as connection:
        connection.execute(ORPHAN)
    engine.dispose()


def test_a_workspace_refuses_a_file_with_orphan_rows(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path, llm_model="none", embedding_model="none")
    Workspace(settings).close()
    # Written the way an older version or another tool would: foreign keys not enforced.
    with contextlib.closing(sqlite3.connect(tmp_path / "zelles.db")) as raw:
        raw.execute(ORPHAN.text)
        raw.commit()
    engine = make_engine(settings.resolved_database_url)
    with pytest.raises(DatabaseDamagedError, match="1 database rows"):
        check_integrity(engine)
    engine.dispose()
    with pytest.raises(DatabaseDamagedError):
        Workspace(settings)
