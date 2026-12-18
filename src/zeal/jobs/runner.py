"""Background analysis jobs with live progress events.

The default runner is in-process (asyncio workers): no Redis, no extra
service, which suits one machine with one local model. Job state is persisted
in the database and the uploaded file is on disk before a job is queued, so a
restart loses no upload: jobs that were queued or running are queued again on
startup. A job interrupted twice while running is marked failed instead, so a
file that brings the server down is not retried for ever. For
horizontal scale, the same ``submit`` interface can be backed by a queue
(arq, Celery, Cloud Tasks) without touching the API.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import uuid
from collections import defaultdict
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select

from zeal.asbestos import read_tender_surveys
from zeal.config import Settings
from zeal.llm.base import LLM, Embedder
from zeal.pipeline import analyze
from zeal.storage.db import JobRow
from zeal.storage.workspace import DocumentNotFoundError, Workspace
from zeal.terms import read_tender

log = logging.getLogger(__name__)


@dataclass
class _Task:
    job_id: str
    document_id: str


RESUMED = "interrupted by a restart; queued again"
INTERRUPTED_TWICE = "interrupted twice by a restart"


class JobManager:
    def __init__(
        self,
        settings: Settings,
        workspace: Workspace,
        *,
        llm: LLM | None,
        embedder: Embedder | None,
        workers: int = 1,
    ) -> None:
        self.settings, self.workspace = settings, workspace
        self.llm, self.embedder = llm, embedder
        self.queue: asyncio.Queue[_Task] = asyncio.Queue()
        self.listeners: dict[str, list[asyncio.Queue[dict[str, Any]]]] = defaultdict(list)
        self.workers = workers
        self._tasks: list[asyncio.Task[None]] = []
        # the asbestos surveys read after a job is done: their OCR can take minutes, and
        # the estimator reads the spec meanwhile
        self.surveying: dict[str, asyncio.Task[None]] = {}

    async def start(self) -> None:
        for task in self._interrupted():
            self.queue.put_nowait(task)
        self._tasks = [asyncio.create_task(self._worker()) for _ in range(self.workers)]

    def _interrupted(self) -> list[_Task]:
        """Queue again the jobs a stop left queued or running, oldest first."""
        again: list[_Task] = []
        given_up: list[str] = []
        with self.workspace.sessions.begin() as session:
            rows = session.scalars(
                select(JobRow)
                .where(JobRow.status.in_(["queued", "running"]))
                .order_by(JobRow.created_at)
            )
            for row in rows:
                if row.status == "running" and row.error == RESUMED:
                    row.status, row.stage, row.message = "failed", "failed", "Failed"
                    row.error = INTERRUPTED_TWICE
                    given_up.append(row.document_id)
                    continue
                row.status, row.stage, row.progress = "queued", "queued", 0.0
                row.message, row.error = "Queued", RESUMED
                again.append(_Task(row.id, row.document_id))
        for document_id in given_up:
            self.workspace.mark_failed(document_id)
        if again or given_up:
            log.info(
                "after a restart: %d job(s) queued again, %d given up", len(again), len(given_up)
            )
        return again

    async def stop(self) -> None:
        for task in [*self._tasks, *self.surveying.values()]:
            task.cancel()
        for task in self._tasks:
            with contextlib.suppress(asyncio.CancelledError):
                await task

    def submit(self, document_id: str) -> str:
        """Queue the analysis of a document whose file ``Workspace.register`` has stored."""
        job_id = uuid.uuid4().hex
        with self.workspace.sessions.begin() as session:
            session.add(
                JobRow(
                    id=job_id,
                    document_id=document_id,
                    status="queued",
                    stage="queued",
                    message="Queued",
                )
            )
        self.queue.put_nowait(_Task(job_id, document_id))
        return job_id

    def status(self, job_id: str) -> dict[str, Any] | None:
        with self.workspace.sessions() as session:
            row = session.get(JobRow, job_id)
            if row is None:
                return None
            return {
                "job_id": row.id,
                "document_id": row.document_id,
                "status": row.status,
                "stage": row.stage,
                "progress": row.progress,
                "message": row.message,
                "error": row.error,
            }

    def subscribe(self, job_id: str) -> asyncio.Queue[dict[str, Any]]:
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self.listeners[job_id].append(queue)
        return queue

    def unsubscribe(self, job_id: str, queue: asyncio.Queue[dict[str, Any]]) -> None:
        if queue in self.listeners.get(job_id, []):
            self.listeners[job_id].remove(queue)

    async def _emit(self, job_id: str, **fields: Any) -> None:
        with self.workspace.sessions.begin() as session:
            row = session.get(JobRow, job_id)
            if row is not None:
                for key, value in fields.items():
                    if hasattr(row, key):
                        setattr(row, key, value)
        event = {"job_id": job_id, **fields}
        for queue in list(self.listeners.get(job_id, [])):
            queue.put_nowait(event)

    async def _worker(self) -> None:
        while True:
            task = await self.queue.get()
            try:
                await self._run(task)
            finally:
                self.queue.task_done()

    async def _read_terms(self, document_id: str) -> None:
        """The consultation rules and contract of a tender that came with its folder; a
        failure here leaves the analysis done and the terms read when first asked for."""
        try:
            if await asyncio.to_thread(self.workspace.folder_files, document_id):
                await asyncio.to_thread(read_tender, self.workspace, document_id, self.settings)
        except Exception:
            log.warning("the tender's terms could not be read", exc_info=True)

    def read_surveys_later(self, document_id: str) -> None:
        """Read a tender's asbestos surveys in the background, once."""
        if document_id in self.surveying:
            return
        task = asyncio.create_task(self._read_surveys(document_id))
        self.surveying[document_id] = task

        def forget(_: asyncio.Task[None]) -> None:
            if self.surveying.get(document_id) is task:
                del self.surveying[document_id]

        task.add_done_callback(forget)

    async def _read_surveys(self, document_id: str) -> None:
        """A failure here leaves the surveys read when first asked for."""
        try:
            if await asyncio.to_thread(self.workspace.folder_files, document_id):
                await asyncio.to_thread(
                    read_tender_surveys, self.workspace, document_id, self.settings
                )
        except Exception:
            log.warning("the tender's asbestos surveys could not be read", exc_info=True)

    async def _run(self, task: _Task) -> None:
        await self._emit(
            task.job_id, status="running", stage="start", progress=0.0, message="Starting"
        )

        async def progress(stage: str, fraction: float, message: str) -> None:
            await self._emit(task.job_id, stage=stage, progress=round(fraction, 3), message=message)

        try:
            try:
                filename, data = await asyncio.to_thread(self.workspace.original, task.document_id)
            except DocumentNotFoundError:
                raise RuntimeError("the uploaded file is no longer on the server") from None
            analysis = await analyze(
                data,
                filename,
                settings=self.settings,
                llm=self.llm,
                embedder=self.embedder,
                progress=progress,
            )
            await asyncio.to_thread(self.workspace.save, analysis)
            await self._read_terms(task.document_id)
        except Exception as exc:
            log.exception("job %s failed", task.job_id)
            self.workspace.mark_failed(task.document_id)
            await self._emit(
                task.job_id, status="failed", stage="failed", error=str(exc), message="Failed"
            )
            return
        await self._emit(
            task.job_id, status="done", stage="done", progress=1.0, message="Done", error=None
        )
        self.read_surveys_later(task.document_id)
