"""The workspace: analysed documents on disk plus their metadata in the database.

Layout, per document (content-addressed id, so no user input reaches a path)::

    data/documents/<id>/original.<ext>
    data/documents/<id>/rendition.pdf      # for page images and highlights
    data/documents/<id>/document.json      # parsed blocks with boxes
    data/documents/<id>/chunks.json
    data/documents/<id>/vectors.npy        # only with an embedding model
    data/documents/<id>/sheet.json
    data/documents/<id>/graph.json
    data/documents/<id>/dpgf.xlsx          # the tender's DPGF, when one was added
    data/documents/<id>/dpgf.json          # its name, size, who added it and when
    data/documents/<id>/dce/NNNN.bin       # every file of the tender folder, numbered
    data/documents/<id>/dce.json           # their paths in the folder, kinds and sizes
    data/documents/<id>/terms.json         # the RC's and contract's terms read from them

Deleting a document removes that folder and every row about it: its jobs, its
feedback and the review of its recap. Nothing of it is kept.
"""

from __future__ import annotations

import asyncio
import json
import re
import secrets
import shutil
import threading
from collections import OrderedDict
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np
from pydantic import TypeAdapter
from sqlalchemy import delete, select

from zeal.config import Settings
from zeal.domain.documents import Chunk, ParsedDocument
from zeal.domain.spec import SpecField, SpecSheet
from zeal.graph.knowledge import KnowledgeGraph
from zeal.llm.base import Embedder
from zeal.pipeline import Analysis
from zeal.retrieval.index import DocumentIndex
from zeal.review import ReviewAction
from zeal.storage.db import (
    DocumentRow,
    FeedbackRow,
    JobRow,
    ReviewRow,
    check_integrity,
    make_engine,
    migrate,
    session_factory,
)

_ID = re.compile(r"^[0-9a-f]{16}$")
_CHUNKS = TypeAdapter(list[Chunk])


class DocumentNotFoundError(KeyError):
    pass


@dataclass
class LoadedDocument:
    """A stored analysis, ready for search, Q&A and tools (implements DocContext)."""

    document_id: str
    document: ParsedDocument
    chunks: list[Chunk]
    index: DocumentIndex
    sheet: SpecSheet
    graph: KnowledgeGraph


class Workspace:
    def __init__(
        self, settings: Settings, *, embedder: Embedder | None = None, cache_size: int = 16
    ) -> None:
        self.settings = settings
        self.root = settings.data_dir / "documents"
        self.root.mkdir(parents=True, exist_ok=True)
        url = settings.resolved_database_url
        migrate(url)
        self.engine = make_engine(url)
        check_integrity(self.engine)
        self.sessions = session_factory(self.engine)
        self.embedder = embedder
        self._cache: OrderedDict[str, LoadedDocument] = OrderedDict()
        self._cache_size = cache_size

    def close(self) -> None:
        """Close the database connections."""
        self.engine.dispose()

    # ------------------------------------------------------------------ paths
    def path(self, document_id: str) -> Path:
        if not _ID.match(document_id):
            raise DocumentNotFoundError(document_id)
        return self.root / document_id

    def exists(self, document_id: str) -> bool:
        try:
            return (self.path(document_id) / "sheet.json").exists()
        except DocumentNotFoundError:
            return False

    def rendition(self, document_id: str) -> Path | None:
        path = self.path(document_id) / "rendition.pdf"
        return path if path.exists() else None

    def original(self, document_id: str) -> tuple[str, bytes]:
        """The uploaded file as it was sent: its name and its bytes."""
        with self.sessions() as session:
            row = session.get(DocumentRow, document_id)
        files = sorted(self.path(document_id).glob("original.*"))
        if row is None or not files:
            raise DocumentNotFoundError(document_id)
        return row.filename, files[0].read_bytes()

    # ------------------------------------------------------------------ write
    def register(
        self,
        document_id: str,
        filename: str,
        media_type: str,
        data: bytes,
        *,
        added_by: str | None = None,
    ) -> None:
        folder = self.path(document_id)
        folder.mkdir(parents=True, exist_ok=True)
        suffix = Path(filename).suffix.lower() or ".bin"
        # Written under another name first: a stop mid-write leaves no half file to analyse.
        partial = folder / f"upload{suffix}.part"
        partial.write_bytes(data)
        stored = folder / f"original{suffix}"
        partial.replace(stored)
        for old in folder.glob("original.*"):
            if old != stored:
                old.unlink()
        with self.sessions.begin() as session:
            row = session.get(DocumentRow, document_id)
            if row is None:
                session.add(
                    DocumentRow(
                        id=document_id,
                        filename=filename,
                        media_type=media_type,
                        size_bytes=len(data),
                        status="pending",
                        added_by=added_by,
                    )
                )
            else:
                row.filename, row.status = filename, "pending"

    def save(self, analysis: Analysis) -> None:
        folder = self.path(analysis.document_id)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "document.json").write_text(analysis.document.model_dump_json())
        (folder / "chunks.json").write_bytes(_CHUNKS.dump_json(analysis.chunks))
        if analysis.index.vectors is not None:
            np.save(folder / "vectors.npy", analysis.index.vectors)
        if analysis.rendition_pdf:
            (folder / "rendition.pdf").write_bytes(analysis.rendition_pdf)
        (folder / "sheet.json").write_text(analysis.sheet.model_dump_json(indent=2))
        (folder / "graph.json").write_text(analysis.graph.model_dump_json())
        with self.sessions.begin() as session:
            row = session.get(DocumentRow, analysis.document_id)
            if row is None:
                row = DocumentRow(
                    id=analysis.document_id,
                    filename=analysis.sheet.filename,
                    media_type=analysis.document.media_type,
                    size_bytes=0,
                )
                session.add(row)
            row.title = analysis.sheet.title
            row.page_count = analysis.document.page_count
            row.model = analysis.sheet.model
            row.requirement_count = len(analysis.sheet.requirements)
            row.cost_usd = analysis.sheet.usage.cost_usd
            row.status = "ready"
        self._cache.pop(analysis.document_id, None)

    # ------------------------------------------------------------------ delete
    def busy(self, document_id: str) -> bool:
        """Whether an analysis of the document is queued or running."""
        with self.sessions() as session:
            job = session.scalar(
                select(JobRow.id)
                .where(JobRow.document_id == document_id, JobRow.status.in_(["queued", "running"]))
                .limit(1)
            )
        return job is not None

    def delete(self, document_id: str) -> bool:
        """Remove a document's files and every row about it. False if there was none."""
        folder = self.path(document_id)
        with self.sessions.begin() as session:
            found = session.get(DocumentRow, document_id) is not None
            for table in (ReviewRow, FeedbackRow, JobRow):
                session.execute(delete(table).where(table.document_id == document_id))
            session.execute(delete(DocumentRow).where(DocumentRow.id == document_id))
        found = found or folder.exists()
        shutil.rmtree(folder, ignore_errors=True)
        self._cache.pop(document_id, None)
        return found

    def added_before(self, days: float, *, now: datetime | None = None) -> list[str]:
        """The documents added more than ``days`` days ago, oldest first."""
        cutoff = (now or datetime.now(UTC)) - timedelta(days=days)
        with self.sessions() as session:
            return list(
                session.scalars(
                    select(DocumentRow.id)
                    .where(DocumentRow.created_at < cutoff)
                    .order_by(DocumentRow.created_at)
                )
            )

    def purge(
        self, days: float, *, now: datetime | None = None, dry_run: bool = False
    ) -> list[str]:
        """Delete the documents added more than ``days`` days ago, except those being analysed."""
        due = [d for d in self.added_before(days, now=now) if not self.busy(d)]
        if not dry_run:
            for document_id in due:
                self.delete(document_id)
        return due

    def mark_failed(self, document_id: str) -> None:
        with self.sessions.begin() as session:
            row = session.get(DocumentRow, document_id)
            if row is not None:
                row.status = "failed"

    # ------------------------------------------------------------------ attached files
    def attach_dpgf(
        self, document_id: str, filename: str, data: bytes, *, by: str | None = None
    ) -> dict[str, Any]:
        """Keep the tender's DPGF beside its CCTP, replacing any earlier one."""
        folder = self.path(document_id)
        if not folder.exists():
            raise DocumentNotFoundError(document_id)
        part = folder / "dpgf.xlsx.part"
        part.write_bytes(data)
        part.replace(folder / "dpgf.xlsx")
        about = {
            "filename": filename,
            "size": len(data),
            "added_by": by,
            "added_at": datetime.now(UTC).isoformat(),
        }
        (folder / "dpgf.json").write_text(json.dumps(about, ensure_ascii=False))
        return about

    def dpgf(self, document_id: str) -> tuple[dict[str, Any], bytes] | None:
        """The tender's DPGF, if one was added: what is known of it and its bytes."""
        folder = self.path(document_id)
        book, about = folder / "dpgf.xlsx", folder / "dpgf.json"
        try:
            return json.loads(about.read_text()), book.read_bytes()
        except FileNotFoundError:  # none, or removed while it was being read
            return None

    def detach_dpgf(self, document_id: str) -> bool:
        """Remove the tender's DPGF. False if it had none."""
        folder = self.path(document_id)
        found = (folder / "dpgf.xlsx").exists()
        for name in ("dpgf.xlsx", "dpgf.json"):
            (folder / name).unlink(missing_ok=True)
        return found

    # ------------------------------------------------------------------ tender folder
    def keep_folder(
        self,
        document_id: str,
        files: list[dict[str, Any]],
        datas: list[bytes],
        lot: dict[str, Any] | None = None,
    ) -> None:
        """Keep every file of the tender's folder beside its CCTP, each under a number (a
        path from an archive is never used as one), with what is known of it, and the
        joinery lot as the consultation rules list it."""
        folder = self.path(document_id)
        if not folder.exists():
            raise DocumentNotFoundError(document_id)
        kept = folder / "dce"
        kept.mkdir(exist_ok=True)
        for old in kept.iterdir():
            old.unlink()
        for n, data in enumerate(datas):
            (kept / f"{n:04d}.bin").write_bytes(data)
        (folder / "dce.json").write_text(json.dumps(files, ensure_ascii=False, indent=2))
        if lot:
            (folder / "lot.json").write_text(json.dumps(lot, ensure_ascii=False, indent=2))
        else:
            (folder / "lot.json").unlink(missing_ok=True)
        (folder / "terms.json").unlink(missing_ok=True)
        (folder / "asbestos.json").unlink(missing_ok=True)
        (folder / "scans.json").unlink(missing_ok=True)

    def folder_lot(self, document_id: str) -> dict[str, Any] | None:
        """The joinery lot as the folder's consultation rules list it, when they do."""
        about = self.path(document_id) / "lot.json"
        return json.loads(about.read_text()) if about.exists() else None

    def folder_files(self, document_id: str) -> list[dict[str, Any]]:
        """The tender folder's files as they were sorted; empty for a tender started from
        its CCTP alone."""
        about = self.path(document_id) / "dce.json"
        return json.loads(about.read_text()) if about.exists() else []

    def terms(self, document_id: str) -> dict[str, Any] | None:
        """The consultation rules' and contract's terms, once read."""
        found = self.path(document_id) / "terms.json"
        return json.loads(found.read_text()) if found.exists() else None

    def save_terms(self, document_id: str, terms: dict[str, Any]) -> None:
        folder = self.path(document_id)
        if not folder.exists():
            raise DocumentNotFoundError(document_id)
        _write_json(folder / "terms.json", terms)

    def asbestos(self, document_id: str) -> dict[str, Any] | None:
        """The asbestos surveys' pages to read, once found."""
        found = self.path(document_id) / "asbestos.json"
        return json.loads(found.read_text()) if found.exists() else None

    def save_asbestos(self, document_id: str, pages: dict[str, Any]) -> None:
        folder = self.path(document_id)
        if not folder.exists():
            raise DocumentNotFoundError(document_id)
        _write_json(folder / "asbestos.json", pages)

    def scans(self, document_id: str) -> list[dict[str, Any]] | None:
        """The folder's written PDFs with their pages that give no text, once looked at."""
        found = self.path(document_id) / "scans.json"
        return json.loads(found.read_text()) if found.exists() else None

    def save_scans(self, document_id: str, scans: list[dict[str, Any]]) -> None:
        folder = self.path(document_id)
        if not folder.exists():
            raise DocumentNotFoundError(document_id)
        _write_json(folder / "scans.json", scans)

    def folder_file(self, document_id: str, n: int) -> bytes | None:
        found = self.path(document_id) / "dce" / f"{n:04d}.bin"
        return found.read_bytes() if found.exists() else None

    # ------------------------------------------------------------------ read
    def list_documents(self) -> list[dict[str, Any]]:
        with self.sessions() as session:
            rows = session.scalars(
                select(DocumentRow).order_by(DocumentRow.created_at.desc())
            ).all()
            return [
                {
                    "id": r.id,
                    "filename": r.filename,
                    "title": r.title,
                    "status": r.status,
                    "pages": r.page_count,
                    "model": r.model,
                    "requirements": r.requirement_count,
                    "cost_usd": r.cost_usd,
                    "added_by": r.added_by,
                    "created_at": r.created_at.isoformat() if r.created_at else None,
                }
                for r in rows
            ]

    def sheet(self, document_id: str) -> SpecSheet:
        path = self.path(document_id) / "sheet.json"
        if not path.exists():
            raise DocumentNotFoundError(document_id)
        return SpecSheet.model_validate_json(path.read_text())

    async def load(self, document_id: str) -> LoadedDocument:
        if document_id in self._cache:
            self._cache.move_to_end(document_id)
            return self._cache[document_id]
        folder = self.path(document_id)
        if not (folder / "sheet.json").exists():
            raise DocumentNotFoundError(document_id)

        def _read() -> tuple[ParsedDocument, list[Chunk], SpecSheet, KnowledgeGraph, Any]:
            vectors_path = folder / "vectors.npy"
            return (
                ParsedDocument.model_validate_json((folder / "document.json").read_text()),
                _CHUNKS.validate_json((folder / "chunks.json").read_bytes()),
                SpecSheet.model_validate_json((folder / "sheet.json").read_text()),
                KnowledgeGraph.model_validate_json((folder / "graph.json").read_text()),
                np.load(vectors_path) if vectors_path.exists() else None,
            )

        document, chunks, sheet, graph, vectors = await asyncio.to_thread(_read)
        embedder = self.embedder if vectors is not None else None
        loaded = LoadedDocument(
            document_id, document, chunks, DocumentIndex(chunks, vectors, embedder), sheet, graph
        )
        self._cache[document_id] = loaded
        if len(self._cache) > self._cache_size:
            self._cache.popitem(last=False)
        return loaded

    # ------------------------------------------------------------------ recap review
    def review(self, document_id: str) -> list[ReviewAction]:
        """The estimator's changes to the document's recap, in the order they were made."""
        with self.sessions() as session:
            rows = session.scalars(
                select(ReviewRow).where(ReviewRow.document_id == document_id).order_by(ReviewRow.id)
            ).all()
        return [
            ReviewAction.model_construct(
                column=r.column_title,
                row=r.row_label,
                field=SpecField(r.field),
                action=r.action,
                value=r.value,
                new_value=r.new_value,
                at=r.created_at,
                by=r.user_name,
            )
            for r in rows
        ]

    def add_review(self, document_id: str, change: ReviewAction, *, by: str | None = None) -> None:
        """Record a change to a recap line, made by ``by`` (the server knows who, not the
        request body)."""
        with self.sessions.begin() as session:
            session.add(
                ReviewRow(
                    document_id=document_id,
                    column_title=change.column,
                    row_label=change.row,
                    field=change.field.value,
                    action=change.action,
                    value=change.value,
                    new_value=change.new_value,
                    user_name=by,
                )
            )

    def write_json(self, document_id: str, name: str, payload: Any) -> None:
        (self.path(document_id) / name).write_text(
            json.dumps(payload, ensure_ascii=False, indent=2)
        )


# Windows refuses to replace a file another thread is replacing at the same moment
_REPLACING = threading.Lock()


def _write_json(path: Path, data: Any) -> None:
    """Write a JSON file whole or not at all. Two requests may write it at once (a summary
    and a terms request both reading a tender for the first time): each writes its own
    part file, so neither moves away the other's, and they take turns to put it in place."""
    part = path.with_name(f"{path.name}.{secrets.token_hex(4)}.part")
    try:
        part.write_text(json.dumps(data, ensure_ascii=False, indent=2))
        with _REPLACING:
            part.replace(path)
    finally:
        part.unlink(missing_ok=True)
