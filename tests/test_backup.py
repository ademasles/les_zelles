"""Backups: one zip a restore checks in full before it writes, into an empty folder only."""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
import shutil
import sqlite3
import zipfile
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import pytest
from alembic import command
from alembic.script import ScriptDirectory
from typer.testing import CliRunner

from zelles.cli import app
from zelles.config import Settings
from zelles.domain.spec import SpecField
from zelles.pipeline import analyze
from zelles.review import ReviewAction
from zelles.storage import backup, db
from zelles.storage.workspace import Workspace

CCTP = (
    "# 2 Menuiseries extérieures\n\n"
    "## 2.1 Fenêtres PVC M1\n\n"
    "Fenêtres en PVC blanc, Uw ≤ 1,3 W/m².K.\n"
)
HEAD = ScriptDirectory.from_config(db._alembic("")).get_current_head()


def _stored(settings: Settings) -> str:
    """A workspace holding one analysed document with one change to its recap; its id."""
    data = CCTP.encode()
    analysis = asyncio.run(analyze(data, "cctp.md", settings=settings))
    workspace = Workspace(settings)
    try:
        workspace.register(analysis.document_id, "cctp.md", "text/markdown", data)
        workspace.save(analysis)
        change = ReviewAction(
            column="M1",
            row="Matériau",
            field=SpecField.FRAME_MATERIAL,
            action="remove",
            value="PVC",
        )
        workspace.add_review(analysis.document_id, change)
    finally:
        workspace.engine.dispose()
    return analysis.document_id


def _elsewhere(settings: Settings, tmp_path: Path) -> Settings:
    return settings.model_copy(update={"data_dir": tmp_path / "restored"})


def _files(folder: Path) -> dict[str, bytes]:
    return {p.name: p.read_bytes() for p in folder.iterdir()}


def _rows(database: Path, table: str) -> int:
    with sqlite3.connect(database) as connection:
        count: int = connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    connection.close()
    return count


def _rewrite(archive: Path, change: Callable[[str, bytes], bytes]) -> None:
    with zipfile.ZipFile(archive) as zf:
        members = [(name, zf.read(name)) for name in zf.namelist()]
    with zipfile.ZipFile(archive, "w") as zf:
        for name, data in members:
            zf.writestr(name, change(name, data))


def test_a_backup_restores_every_document_with_its_files_and_review(
    settings: Settings, tmp_path: Path
) -> None:
    doc = _stored(settings)
    made = backup.backup(settings, tmp_path / "backups", now=datetime(2026, 12, 13, 18, tzinfo=UTC))
    assert made.path.name == "zelles-backup-20261213-180000.zip"
    assert made.documents == 1 and made.files == len(_files(settings.data_dir / "documents" / doc))

    target = _elsewhere(settings, tmp_path)
    manifest = backup.restore(made.path, target)
    assert manifest.documents == 1 and manifest.revision == HEAD
    restored = target.data_dir / "documents" / doc
    assert _files(restored) == _files(settings.data_dir / "documents" / doc)
    workspace = Workspace(target)
    try:
        assert [d["id"] for d in workspace.list_documents()] == [doc]
        assert workspace.sheet(doc).requirements
        assert [(c.action, c.value) for c in workspace.review(doc)] == [("remove", "PVC")]
    finally:
        workspace.engine.dispose()
    assert sorted(p.name for p in target.data_dir.iterdir()) == ["documents", "zelles.db"]


def test_a_document_deleted_while_the_backup_runs_leaves_the_database_copy_too(
    settings: Settings, tmp_path: Path
) -> None:
    doc = _stored(settings)
    shutil.rmtree(settings.data_dir / "documents" / doc)  # its rows are still in the database
    made = backup.backup(settings, tmp_path / "backups")
    assert (made.documents, made.files) == (0, 0)

    target = _elsewhere(settings, tmp_path)
    backup.restore(made.path, target)
    database = target.data_dir / "zelles.db"
    assert _rows(database, "documents") == _rows(database, "recap_reviews") == 0


def test_a_document_being_analysed_keeps_only_its_upload(
    settings: Settings, tmp_path: Path
) -> None:
    doc = _stored(settings)
    with sqlite3.connect(settings.data_dir / "zelles.db") as connection:
        connection.execute(
            "INSERT INTO jobs (id, document_id, status, stage, progress, message, options,"
            " created_at, updated_at) VALUES ('j1', ?, 'running', 'extract', 0.5, '', '{}',"
            " '2026-12-13', '2026-12-13')",
            (doc,),
        )
    connection.close()
    made = backup.backup(settings, tmp_path / "backups")
    assert made.documents == 1
    with zipfile.ZipFile(made.path) as zf:
        assert [n for n in zf.namelist() if n.startswith("documents/")] == [
            f"documents/{doc}/original.md"
        ]


def test_keep_removes_the_oldest_backups_and_nothing_else(
    settings: Settings, tmp_path: Path
) -> None:
    _stored(settings)
    folder = tmp_path / "backups"
    folder.mkdir()
    older = [folder / f"zelles-backup-2026010{day}-000000.zip" for day in (1, 2)]
    for path in older:
        path.write_bytes(b"an older backup")
    (folder / "notes.txt").write_text("mine")

    made = backup.backup(settings, folder, keep=2)
    assert made.removed == [older[0]]
    assert sorted(p.name for p in folder.iterdir()) == sorted(
        [older[1].name, made.path.name, "notes.txt"]
    )
    behind = backup.backup(settings, folder, keep=1, now=datetime(2025, 1, 1, tzinfo=UTC))
    assert behind.removed == [older[1], made.path]  # a clock gone back keeps the new one


def test_a_restore_never_writes_over_documents(settings: Settings, tmp_path: Path) -> None:
    doc = _stored(settings)
    made = backup.backup(settings, tmp_path / "backups")
    before = _files(settings.data_dir / "documents" / doc)
    with pytest.raises(backup.BackupError, match="already holds 1 document"):
        backup.restore(made.path, settings)
    assert _files(settings.data_dir / "documents" / doc) == before


def test_a_damaged_archive_is_refused_before_anything_is_written(
    settings: Settings, tmp_path: Path
) -> None:
    doc = _stored(settings)
    made = backup.backup(settings, tmp_path / "backups")
    _rewrite(made.path, lambda name, data: data + b"!" if name.endswith("sheet.json") else data)

    target = _elsewhere(settings, tmp_path)
    with pytest.raises(backup.BackupError, match=f"documents/{doc}/sheet.json does not match"):
        backup.restore(made.path, target)
    assert list(target.data_dir.iterdir()) == []  # nor the staging folder
    with pytest.raises(backup.BackupError, match="does not match"):
        backup.restore(made.path, target, check_only=True)


def test_a_name_that_would_leave_the_data_folder_is_refused(
    settings: Settings, tmp_path: Path
) -> None:
    _stored(settings)
    made = backup.backup(settings, tmp_path / "backups")
    evil = b"outside"
    entry = {"size": len(evil), "sha256": hashlib.sha256(evil).hexdigest()}

    def add_a_file(name: str, data: bytes) -> bytes:
        if name != "manifest.json":
            return data
        manifest = json.loads(data)
        manifest["files"]["../evil.txt"] = entry
        return json.dumps(manifest).encode()

    _rewrite(made.path, add_a_file)
    with zipfile.ZipFile(made.path, "a") as zf:
        zf.writestr("../evil.txt", evil)
    target = _elsewhere(settings, tmp_path)
    with pytest.raises(backup.BackupError, match="unexpected file in the archive"):
        backup.restore(made.path, target)
    assert not (tmp_path / "evil.txt").exists() and not target.data_dir.exists()


def test_a_check_reads_every_file_and_writes_nothing(settings: Settings, tmp_path: Path) -> None:
    _stored(settings)
    made = backup.backup(settings, tmp_path / "backups")
    target = _elsewhere(settings, tmp_path)
    assert backup.restore(made.path, target, check_only=True).documents == 1
    assert not target.data_dir.exists()


def test_an_older_backup_comes_back_up_to_date(settings: Settings, tmp_path: Path) -> None:
    url = settings.resolved_database_url
    db.make_engine(url).dispose()
    command.upgrade(db._alembic(url), "0002")  # before the recap reviews were kept
    made = backup.backup(settings, tmp_path / "backups")
    target = _elsewhere(settings, tmp_path)
    assert backup.restore(made.path, target).revision == "0002"
    with sqlite3.connect(target.data_dir / "zelles.db") as connection:
        assert connection.execute("SELECT version_num FROM alembic_version").fetchone() == (HEAD,)
    connection.close()
    assert _rows(target.data_dir / "zelles.db", "recap_reviews") == 0


def test_a_backup_from_a_newer_version_is_refused(settings: Settings, tmp_path: Path) -> None:
    _stored(settings)
    made = backup.backup(settings, tmp_path / "backups")

    def newer(name: str, data: bytes) -> bytes:
        if name != "manifest.json":
            return data
        return json.dumps({**json.loads(data), "revision": "9999"}).encode()

    _rewrite(made.path, newer)
    with pytest.raises(backup.BackupError, match="update zelles"):
        backup.restore(made.path, _elsewhere(settings, tmp_path))


def test_only_a_sqlite_database_is_backed_up(settings: Settings, tmp_path: Path) -> None:
    elsewhere = settings.model_copy(update={"database_url": "postgresql://db.example/zelles"})
    with pytest.raises(backup.BackupError, match="pg_dump"):
        backup.backup(elsewhere, tmp_path / "backups")


def test_the_commands_back_up_check_and_restore(settings: Settings, tmp_path: Path) -> None:
    _stored(settings)
    env = {"COLUMNS": "200"}

    def run(*args: str) -> tuple[int, str]:
        result = CliRunner().invoke(app, list(args), env=env)
        return result.exit_code, re.sub(r"\x1b\[[0-9;]*m", "", result.output)

    code, out = run("backup", str(tmp_path / "backups"), "--data-dir", str(settings.data_dir))
    assert code == 0 and out.startswith("1 document(s), ")
    archive = next((tmp_path / "backups").glob("zelles-backup-*.zip"))
    new = str(tmp_path / "restored")
    code, out = run("restore", str(archive), "--data-dir", new, "--check")
    assert code == 0 and "checked, every file matches" in out
    assert run("restore", str(archive), "--data-dir", new)[0] == 0
    code, out = run("restore", str(archive), "--data-dir", new)
    assert code == 1 and "already holds 1 document(s)" in out
