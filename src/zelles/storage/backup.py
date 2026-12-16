"""Backups of the workspace: the database and every document's files in one zip archive.

``backup`` runs while the server runs. It copies the SQLite database with SQLite's online
backup API, then the folders of the documents that copy lists: a document deleted
meanwhile leaves the copy too, one added meanwhile waits for the next backup, and one
being analysed keeps only its upload, since its analysis is still being written.
``manifest.json`` gives the size and SHA-256 of every other file in the archive.

``restore`` fills a data folder that holds no document, with the server stopped. It checks
every file against the manifest, and the database's integrity, before it moves anything
into place, then runs the migrations, so a backup made by an older version comes back up
to date.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import shutil
import sqlite3
import stat
import tempfile
import time
import zipfile
import zlib
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import IO

from pydantic import BaseModel, Field, ValidationError

from zelles import __version__
from zelles.config import Settings
from zelles.storage.db import known_revisions, migrate

FORMAT = 1
MANIFEST = "manifest.json"
DATABASE = "zelles.db"
_CHUNK = 1 << 20
_ZIP64_ABOVE = 1 << 30
_ZIP_EPOCH = 315_619_200.0  # 1980-01-02: zip dates start in 1980
_ID = re.compile(r"^[0-9a-f]{16}$")
_ARCHIVE = re.compile(r"^zelles-backup-\d{8}-\d{6}\.zip$")
_MEMBER = re.compile(r"^documents/[0-9a-f]{16}/(?!\.\.?$)[^/\\\x00]+$")
# The rows about a document, children first; a table an older schema lacks is skipped.
_ROWS_OF_A_DOCUMENT = {
    "jobs": "document_id",
    "feedback": "document_id",
    "recap_reviews": "document_id",
    "documents": "id",
}


class BackupError(RuntimeError):
    """A backup or restore that cannot go on: the message says why, and what to do."""


class FileEntry(BaseModel):
    size: int = Field(ge=0)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class Manifest(BaseModel):
    """What a backup holds, written as ``manifest.json`` at its root."""

    format: int
    zelles: str = Field(description="The version that made the backup.")
    created_at: datetime
    revision: str | None = Field(description="The database's schema revision.")
    documents: int = Field(ge=0)
    files: dict[str, FileEntry] = Field(description="Every other file of the archive.")


@dataclass(frozen=True)
class BackupResult:
    path: Path
    documents: int
    files: int  # the documents' files, the database left out
    size_bytes: int
    removed: list[Path] = field(default_factory=list)


def database_file(settings: Settings) -> Path:
    """The workspace's SQLite file. Another database is backed up with its own tool."""
    url = settings.resolved_database_url
    if not url.startswith("sqlite:///"):
        raise BackupError(
            "the database is not a SQLite file: back it up with its own tool "
            "(pg_dump for PostgreSQL), and the data folder with a file backup"
        )
    return Path(url.removeprefix("sqlite:///"))


# --------------------------------------------------------------------------- backup
def backup(
    settings: Settings, folder: Path, *, keep: int | None = None, now: datetime | None = None
) -> BackupResult:
    """Write ``zelles-backup-<UTC time>.zip`` into *folder*; with *keep*, then remove the
    backups there past the *keep* newest."""
    if keep is not None and keep < 1:
        raise ValueError("keep at least one backup")
    database = database_file(settings)
    if not database.is_file():
        raise BackupError(f"no database at {database}: give the server's data folder")
    created = now or datetime.now(UTC)
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"zelles-backup-{created:%Y%m%d-%H%M%S}.zip"
    if target.exists():
        raise BackupError(f"{target} already exists")
    partial = target.with_name(f"{target.name}.partial")
    try:
        with tempfile.TemporaryDirectory(prefix="zelles-backup-") as tmp:
            copy = Path(tmp) / DATABASE
            _copy_database(database, copy)
            manifest = _write(partial, copy, settings.data_dir / "documents", created)
        partial.replace(target)
    finally:
        partial.unlink(missing_ok=True)
    removed = _prune(folder, keep, target) if keep else []
    return BackupResult(
        target, manifest.documents, len(manifest.files) - 1, target.stat().st_size, removed
    )


def _copy_database(database: Path, copy: Path) -> None:
    """A consistent copy, even while the server writes: SQLite's online backup."""
    try:
        source = _read_only(database)
        target = sqlite3.connect(copy)
        try:
            source.backup(target)
        finally:
            target.close()
            source.close()
    except sqlite3.Error as exc:
        raise BackupError(f"could not read {database}: {exc}") from exc
    _check_database(copy)


def _write(path: Path, copy: Path, documents: Path, created: datetime) -> Manifest:
    ids = _document_ids(copy)
    gone = [i for i in ids if not _ID.match(i)]
    busy = _being_analysed(copy)
    files: dict[str, FileEntry] = {}
    with path.open("xb") as raw:
        with zipfile.ZipFile(raw, "w", zipfile.ZIP_DEFLATED) as archive:
            for document_id in ids:
                if document_id in gone:
                    continue
                with contextlib.ExitStack() as stack:
                    opened = _open_folder(documents / document_id, stack)
                    if opened is None:
                        gone.append(document_id)
                        continue
                    for name, handle in opened:
                        if document_id in busy and not name.startswith("original."):
                            continue
                        member = f"documents/{document_id}/{name}"
                        files[member] = _add(archive, member, handle)
            _forget(copy, gone)
            with copy.open("rb") as handle:
                files[DATABASE] = _add(archive, DATABASE, handle)
            manifest = Manifest(
                format=FORMAT,
                zelles=__version__,
                created_at=created,
                revision=_revision(copy),
                documents=len(ids) - len(gone),
                files=files,
            )
            archive.writestr(MANIFEST, manifest.model_dump_json(indent=2))
        raw.flush()
        os.fsync(raw.fileno())
    return manifest


def _open_folder(
    folder: Path, stack: contextlib.ExitStack[bool | None]
) -> list[tuple[str, IO[bytes]]] | None:
    """Open every file of a document's folder before reading any, so that a delete from
    then on cannot cut the copy short; None when the folder is gone, or going."""
    try:
        return [
            (path.name, stack.enter_context(path.open("rb")))
            for path in sorted(folder.iterdir())
            if not path.is_symlink() and not path.is_dir()
        ]
    except FileNotFoundError:
        return None


def _add(archive: zipfile.ZipFile, member: str, handle: IO[bytes]) -> FileEntry:
    info = os.fstat(handle.fileno())
    entry = zipfile.ZipInfo(member, date_time=_zip_time(info.st_mtime))
    entry.compress_type = zipfile.ZIP_DEFLATED
    entry.external_attr = (stat.S_IFREG | 0o600) << 16  # owner only, for an unzip by hand
    digest, size = hashlib.sha256(), 0
    with archive.open(entry, "w", force_zip64=info.st_size > _ZIP64_ABOVE) as out:
        while chunk := handle.read(_CHUNK):
            digest.update(chunk)
            out.write(chunk)
            size += len(chunk)
    return FileEntry(size=size, sha256=digest.hexdigest())


def _zip_time(mtime: float) -> tuple[int, int, int, int, int, int]:
    t = time.localtime(max(mtime, _ZIP_EPOCH))
    return (t.tm_year, t.tm_mon, t.tm_mday, t.tm_hour, t.tm_min, t.tm_sec)


def _document_ids(database: Path) -> list[str]:
    with contextlib.closing(sqlite3.connect(database)) as connection:
        try:
            return [row[0] for row in connection.execute("SELECT id FROM documents ORDER BY id")]
        except sqlite3.OperationalError as exc:
            raise BackupError(f"not a zelles database: {exc}") from exc


def _being_analysed(database: Path) -> set[str]:
    """Documents with a job queued or running: the restored server marks it failed."""
    with contextlib.closing(sqlite3.connect(database)) as connection:
        rows = connection.execute(
            "SELECT document_id FROM jobs WHERE status IN ('queued', 'running')"
        ).fetchall()
    return {row[0] for row in rows}


def _forget(database: Path, ids: list[str]) -> None:
    """Delete every row about these documents from the copy of the database."""
    if not ids:
        return
    with contextlib.closing(sqlite3.connect(database)) as connection, connection:
        tables = {r[0] for r in connection.execute("SELECT name FROM sqlite_master")}
        for table, column in _ROWS_OF_A_DOCUMENT.items():
            if table in tables:  # names from the constant above, never from input
                sql = f"DELETE FROM {table} WHERE {column} = ?"  # noqa: S608
                connection.executemany(sql, [(i,) for i in ids])


def _revision(database: Path) -> str | None:
    with contextlib.closing(sqlite3.connect(database)) as connection:
        try:
            row = connection.execute("SELECT version_num FROM alembic_version").fetchone()
        except sqlite3.OperationalError:
            return None
    return str(row[0]) if row else None


def _prune(folder: Path, keep: int, made: Path) -> list[Path]:
    """Remove the oldest backups, keeping *keep* with the one just *made*, even if the
    clock went back. Any other file is left alone."""
    older = sorted(
        p for p in folder.iterdir() if _ARCHIVE.match(p.name) and p.is_file() and p != made
    )
    removed = older[: max(len(older) - keep + 1, 0)]
    for path in removed:
        path.unlink()
    return removed


def _read_only(database: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"{database.resolve().as_uri()}?mode=ro", uri=True)


def _check_database(path: Path) -> None:
    connection = _read_only(path)
    try:
        verdict = connection.execute("PRAGMA integrity_check").fetchone()[0]
    except sqlite3.DatabaseError as exc:
        raise BackupError(f"the database is damaged: {exc}") from exc
    finally:
        connection.close()
    if verdict != "ok":
        raise BackupError(f"the database is damaged: {verdict}")


# -------------------------------------------------------------------------- restore
def restore(archive_path: Path, settings: Settings, *, check_only: bool = False) -> Manifest:
    """Check a backup, then, unless *check_only*, restore it into an empty data folder."""
    database = database_file(settings)
    try:
        archive = zipfile.ZipFile(archive_path)
    except (zipfile.BadZipFile, OSError) as exc:
        raise BackupError(f"{archive_path.name} is not a zip archive: {exc}") from exc
    with archive:
        manifest = read_manifest(archive)
        if check_only:
            with tempfile.TemporaryDirectory(prefix="zelles-check-") as tmp:
                _unpack(archive, manifest, Path(tmp), only={DATABASE})
            return manifest
        _check_empty(settings.data_dir, database)
        settings.data_dir.mkdir(parents=True, exist_ok=True)
        _check_room(manifest, settings.data_dir)
        # staged in the data folder, so that moving into place is a rename
        with tempfile.TemporaryDirectory(prefix=".zelles-restore-", dir=settings.data_dir) as tmp:
            staging = Path(tmp)
            _unpack(archive, manifest, staging)
            documents = settings.data_dir / "documents"
            documents.mkdir(exist_ok=True)
            if (staging / "documents").is_dir():
                for folder in sorted((staging / "documents").iterdir()):
                    shutil.move(folder, documents / folder.name)
            database.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(staging / DATABASE, database)
    migrate(settings.resolved_database_url)
    return manifest


def read_manifest(archive: zipfile.ZipFile) -> Manifest:
    """The archive's manifest, once its names, entries and schema revision are checked."""
    try:
        raw = json.loads(archive.read(MANIFEST))
    except KeyError as exc:
        raise BackupError("no manifest.json: not a zelles backup") from exc
    except ValueError as exc:
        raise BackupError("manifest.json is damaged") from exc
    made_by = raw.get("format") if isinstance(raw, dict) else None
    if made_by != FORMAT:
        raise BackupError(f"backup format {made_by!r}: this version of zelles reads {FORMAT}")
    try:
        manifest = Manifest.model_validate(raw)
    except ValidationError as exc:
        raise BackupError("manifest.json is damaged") from exc
    entries = archive.infolist()
    names = {e.filename for e in entries}
    if len(names) != len(entries) or names != {MANIFEST, *manifest.files}:
        raise BackupError("the archive's files differ from its manifest: it is damaged")
    for entry in entries:
        name = entry.filename
        if name not in (MANIFEST, DATABASE) and not _MEMBER.match(name):
            raise BackupError(f"unexpected file in the archive: {name!r}")
        if entry.is_dir() or stat.S_ISLNK(entry.external_attr >> 16):
            raise BackupError(f"unexpected entry in the archive: {name!r}")
    if DATABASE not in manifest.files:
        raise BackupError("the archive holds no database")
    if manifest.revision is not None and manifest.revision not in known_revisions():
        raise BackupError(
            f"made by zelles {manifest.zelles}, whose database is newer than this "
            f"version's ({__version__}): update zelles, then restore"
        )
    return manifest


def _unpack(
    archive: zipfile.ZipFile, manifest: Manifest, into: Path, *, only: set[str] | None = None
) -> None:
    """Check every file against the manifest, writing those in *only* (all by default)."""
    for name, entry in manifest.files.items():
        _extract(archive, name, entry, into / name if only is None or name in only else None)
    _check_database(into / DATABASE)


def _extract(archive: zipfile.ZipFile, name: str, entry: FileEntry, target: Path | None) -> None:
    digest, size = hashlib.sha256(), 0
    try:
        with contextlib.ExitStack() as stack:
            source = stack.enter_context(archive.open(name))
            out: IO[bytes] | None = None
            if target is not None:
                target.parent.mkdir(parents=True, exist_ok=True)
                out = stack.enter_context(target.open("xb"))
            while chunk := source.read(_CHUNK):
                size += len(chunk)
                if size > entry.size:
                    break
                digest.update(chunk)
                if out is not None:
                    out.write(chunk)
    except (zipfile.BadZipFile, zlib.error, EOFError) as exc:
        raise BackupError(f"{name} is damaged in the archive: {exc}") from exc
    if size != entry.size or digest.hexdigest() != entry.sha256:
        raise BackupError(f"{name} does not match the manifest: the archive is damaged")


def _check_empty(data_dir: Path, database: Path) -> None:
    if database.is_file():
        # In write-ahead mode a reader leaves -wal and -shm files behind. The last connection
        # to close removes them, so they stay only while a server still holds the database.
        with (
            contextlib.closing(sqlite3.connect(database)) as connection,
            contextlib.suppress(sqlite3.Error),
        ):
            connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    for suffix in ("-journal", "-wal", "-shm"):
        if database.with_name(database.name + suffix).exists():
            raise BackupError(f"{database.name}{suffix} exists: stop the server, then restore")
    held = 0
    if database.is_file():
        with (
            contextlib.closing(_read_only(database)) as connection,
            contextlib.suppress(sqlite3.OperationalError),
        ):
            held = connection.execute("SELECT COUNT(*) FROM documents").fetchone()[0]
    documents = data_dir / "documents"
    if documents.is_dir():
        held = max(held, sum(1 for _ in documents.iterdir()))
    if held:
        raise BackupError(
            f"{data_dir} already holds {held} document(s): restore into an empty data "
            "folder, or move this one aside first"
        )


def _check_room(manifest: Manifest, data_dir: Path) -> None:
    need = sum(entry.size for entry in manifest.files.values())
    free = shutil.disk_usage(data_dir).free
    if need > free:
        raise BackupError(
            f"the backup needs {need / 1e6:.0f} MB and the disk has {free / 1e6:.0f} MB free"
        )
