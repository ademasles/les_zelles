"""A restart loses no upload: interrupted analyses are queued again from the file on disk."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from zeal.config import Settings
from zeal.jobs.runner import INTERRUPTED_TWICE, RESUMED, JobManager
from zeal.pipeline import document_id_for
from zeal.storage.db import JobRow
from zeal.storage.workspace import Workspace


def _manager(settings: Settings) -> tuple[Workspace, JobManager]:
    workspace = Workspace(settings)
    return workspace, JobManager(settings, workspace, llm=None, embedder=None)


def _queued(settings: Settings, data: bytes) -> tuple[str, str]:
    """An upload registered and queued by a server that stops before analysing it."""
    workspace, jobs = _manager(settings)
    document_id = document_id_for(data)
    workspace.register(document_id, "cctp.md", "text/markdown", data)
    job_id = jobs.submit(document_id)
    workspace.close()
    return document_id, job_id


async def _until_over(jobs: JobManager, job_id: str) -> dict[str, object]:
    for _ in range(400):
        status = jobs.status(job_id)
        assert status is not None
        if status["status"] in ("done", "failed"):
            return status
        await asyncio.sleep(0.05)
    raise AssertionError("job did not finish")


def _restart(settings: Settings, job_id: str) -> tuple[dict[str, object], Workspace]:
    async def run() -> tuple[dict[str, object], Workspace]:
        workspace, jobs = _manager(settings)
        await jobs.start()
        try:
            return await _until_over(jobs, job_id), workspace
        finally:
            await jobs.stop()

    return asyncio.run(run())


def test_a_queued_upload_is_analysed_after_a_restart(
    settings: Settings, sample_bytes: bytes
) -> None:
    document_id, job_id = _queued(settings, sample_bytes)
    status, workspace = _restart(settings, job_id)
    assert status["status"] == "done" and status["error"] is None
    assert workspace.exists(document_id)
    workspace.close()


def test_a_job_interrupted_while_running_is_run_once_more(
    settings: Settings, sample_bytes: bytes
) -> None:
    _, job_id = _queued(settings, sample_bytes)
    workspace = Workspace(settings)
    with workspace.sessions.begin() as session:
        row = session.get(JobRow, job_id)
        assert row is not None
        row.status = "running"
    workspace.close()
    status, workspace = _restart(settings, job_id)
    assert status["status"] == "done"
    workspace.close()


def test_a_job_interrupted_twice_is_given_up(settings: Settings, sample_bytes: bytes) -> None:
    document_id, job_id = _queued(settings, sample_bytes)
    workspace = Workspace(settings)
    with workspace.sessions.begin() as session:
        row = session.get(JobRow, job_id)
        assert row is not None
        row.status, row.error = "running", RESUMED
    workspace.close()
    status, workspace = _restart(settings, job_id)
    assert status["status"] == "failed" and status["error"] == INTERRUPTED_TWICE
    assert not workspace.busy(document_id)
    workspace.close()


def test_a_job_whose_file_is_gone_fails_with_a_plain_reason(
    settings: Settings, sample_bytes: bytes
) -> None:
    document_id, job_id = _queued(settings, sample_bytes)
    for file in (settings.data_dir / "documents" / document_id).glob("original.*"):
        file.unlink()
    status, workspace = _restart(settings, job_id)
    assert status["status"] == "failed"
    assert status["error"] == "the uploaded file is no longer on the server"
    workspace.close()


def test_an_upload_is_stored_whole_or_not_at_all(
    settings: Settings, sample_bytes: bytes, monkeypatch: pytest.MonkeyPatch
) -> None:
    workspace = Workspace(settings)
    document_id = document_id_for(sample_bytes)

    def stop(self: Path, target: Path) -> Path:
        raise OSError("stopped mid-write")

    monkeypatch.setattr(Path, "replace", stop)
    with pytest.raises(OSError, match="stopped"):
        workspace.register(document_id, "cctp.md", "text/markdown", sample_bytes)
    assert list((settings.data_dir / "documents" / document_id).glob("original.*")) == []
    monkeypatch.undo()
    workspace.register(document_id, "cctp.md", "text/markdown", sample_bytes)
    assert workspace.original(document_id) == ("cctp.md", sample_bytes)
    workspace.close()


def test_a_dpgf_removed_while_it_is_read_is_none(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    workspace = Workspace(settings)
    document_id = document_id_for(b"cctp")
    workspace.register(document_id, "cctp.md", "text/markdown", b"cctp")
    assert workspace.dpgf(document_id) is None
    workspace.attach_dpgf(document_id, "dpgf.xlsx", b"book")
    assert workspace.dpgf(document_id) is not None
    # another request takes it away between reading what is known of it and its bytes
    monkeypatch.setattr(
        Path, "read_bytes", lambda self: (_ for _ in ()).throw(FileNotFoundError(self))
    )
    assert workspace.dpgf(document_id) is None
    workspace.close()
