"""Relational metadata: documents, jobs, reviewer feedback, recap reviews, users and company
settings (SQLAlchemy 2, Alembic)."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from sqlalchemy import (
    JSON,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    create_engine,
    event,
    text,
)
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker

if TYPE_CHECKING:
    from alembic.config import Config


SQLITE_PRAGMAS = (
    "journal_mode=WAL",
    "synchronous=NORMAL",
    "foreign_keys=ON",
    "busy_timeout=5000",
)


def _now() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    pass


class DocumentRow(Base):
    __tablename__ = "documents"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    filename: Mapped[str] = mapped_column(String(255))
    title: Mapped[str | None] = mapped_column(String(255), nullable=True)
    media_type: Mapped[str] = mapped_column(String(128))
    size_bytes: Mapped[int] = mapped_column(Integer)
    page_count: Mapped[int] = mapped_column(Integer, default=0)
    model: Mapped[str | None] = mapped_column(String(128), nullable=True)
    requirement_count: Mapped[int] = mapped_column(Integer, default=0)
    cost_usd: Mapped[float | None] = mapped_column(Float, nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="pending")
    added_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now
    )


class JobRow(Base):
    __tablename__ = "jobs"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    document_id: Mapped[str] = mapped_column(
        ForeignKey("documents.id", ondelete="CASCADE"), index=True
    )
    status: Mapped[str] = mapped_column(String(32), default="queued")  # queued|running|done|failed
    stage: Mapped[str] = mapped_column(String(32), default="queued")
    progress: Mapped[float] = mapped_column(Float, default=0.0)
    message: Mapped[str] = mapped_column(Text, default="")
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    options: Mapped[dict[str, object]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now
    )


class FeedbackRow(Base):
    """A reviewer's verdict on one extracted value. Grows the evaluation set over time."""

    __tablename__ = "feedback"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    document_id: Mapped[str] = mapped_column(
        ForeignKey("documents.id", ondelete="CASCADE"), index=True
    )
    field: Mapped[str] = mapped_column(String(64))
    value: Mapped[str] = mapped_column(Text)
    verdict: Mapped[str] = mapped_column(String(16))  # correct|incorrect|missing
    corrected_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    chunk_id: Mapped[str | None] = mapped_column(String(16), nullable=True)
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    user_name: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class ReviewRow(Base):
    """One change an estimator made to a line of a drafted recap (see zeal.review)."""

    __tablename__ = "recap_reviews"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    document_id: Mapped[str] = mapped_column(
        ForeignKey("documents.id", ondelete="CASCADE"), index=True
    )
    column_title: Mapped[str] = mapped_column(Text)
    row_label: Mapped[str] = mapped_column(Text)
    field: Mapped[str] = mapped_column(String(64))
    action: Mapped[str] = mapped_column(String(16))  # edit|remove|restore|add
    value: Mapped[str] = mapped_column(Text, default="")
    new_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    user_name: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class UserRow(Base):
    """A person who may use the server, with a personal key kept only as its SHA-256.

    A user is revoked, never deleted, so the names on past reviews stay meaningful.
    """

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(64), unique=True)
    role: Mapped[str] = mapped_column(String(16), default="member")  # member|admin
    key_hash: Mapped[str] = mapped_column(String(64), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class SettingRow(Base):
    """One saved version of a company setting (its drop rules…): a change adds a row, so
    the history of who changed what stays, and goes in backups with the database."""

    __tablename__ = "company_settings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(64), index=True)
    value: Mapped[dict[str, object]] = mapped_column(JSON)
    user_name: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


# The database's name before the product was named Zeal.
_OLD_NAME = "zelles.db"


def _take_old_database(path: Path) -> None:
    """A data folder from before the rename keeps its database: it is renamed to zeal.db,
    with its write-ahead files, the first time the folder is opened."""
    old = path.with_name(_OLD_NAME)
    if path.name != "zeal.db" or path.exists() or not old.exists():
        return
    for suffix in ("", "-wal", "-shm"):
        part = old.with_name(old.name + suffix)
        if part.exists():
            part.rename(path.with_name(path.name + suffix))


def make_engine(url: str) -> Engine:
    if url.startswith("sqlite:///"):
        path = Path(url.removeprefix("sqlite:///"))
        path.parent.mkdir(parents=True, exist_ok=True)
        _take_old_database(path)
        engine = create_engine(url, connect_args={"check_same_thread": False})
        event.listen(engine, "connect", _sqlite_pragmas)
        return engine
    return create_engine(url, pool_pre_ping=True)


def _sqlite_pragmas(connection: Any, _record: object) -> None:
    """Set on every new SQLite connection: SQLite forgets all but the journal mode.

    Write-ahead logging lets readers go on while a job writes; foreign keys are not enforced
    unless asked; a writer waits for another one instead of failing at once.
    """
    cursor = connection.cursor()
    try:
        for pragma in SQLITE_PRAGMAS:
            cursor.execute(f"PRAGMA {pragma}")
    finally:
        cursor.close()


class DatabaseDamagedError(RuntimeError):
    """SQLite's own check found the database file damaged."""


def check_integrity(engine: Engine) -> None:
    """Refuse a damaged SQLite file at start, before anything is written to it."""
    if engine.dialect.name != "sqlite":
        return
    with engine.connect() as connection:
        found = [str(row[0]) for row in connection.execute(text("PRAGMA quick_check"))]
        orphans = connection.execute(text("PRAGMA foreign_key_check")).fetchall()
    if found != ["ok"]:
        raise DatabaseDamagedError(
            "the database file is damaged (" + "; ".join(found[:3]) + "): restore a backup "
            "with `zeal restore`"
        )
    if orphans:
        raise DatabaseDamagedError(
            f"{len(orphans)} database rows point to a document that no longer exists: "
            "restore a backup with `zeal restore`"
        )


def _alembic(url: str) -> Config:
    from alembic.config import Config  # noqa: PLC0415

    cfg = Config()
    cfg.set_main_option("script_location", str(Path(__file__).parent / "migrations"))
    cfg.set_main_option("sqlalchemy.url", url)
    return cfg


def migrate(url: str) -> None:
    """Bring the schema to the latest Alembic revision."""
    from alembic import command  # noqa: PLC0415

    make_engine(url).dispose()  # creates the SQLite parent directory
    command.upgrade(_alembic(url), "head")


def known_revisions() -> set[str]:
    """Every schema revision this version can migrate from."""
    from alembic.script import ScriptDirectory  # noqa: PLC0415

    return {r.revision for r in ScriptDirectory.from_config(_alembic("")).walk_revisions()}


def session_factory(engine: Engine) -> sessionmaker:  # type: ignore[type-arg]
    return sessionmaker(bind=engine, expire_on_commit=False)
