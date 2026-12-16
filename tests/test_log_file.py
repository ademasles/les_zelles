"""The server keeps a log file in its data folder, and no tender text reaches it."""

from __future__ import annotations

import json
import logging
import time
from pathlib import Path

from fastapi.testclient import TestClient

from tests.conftest import SIGNED_IN
from zelles.api.app import create_app
from zelles.config import Settings
from zelles.observability import LOG_FILE, configure_logging


def _flush() -> None:
    for handler in logging.getLogger().handlers:
        handler.flush()


def test_an_analysis_leaves_no_passage_in_the_log(
    settings: Settings, sample_text: str, sample_bytes: bytes
) -> None:
    wordy = settings.model_copy(update={"log_level": "DEBUG"})
    with TestClient(create_app(wordy), headers=SIGNED_IN) as client:
        job = client.post(
            "/api/v1/documents", files={"file": ("cctp.md", sample_bytes, "text/markdown")}
        ).json()
        for _ in range(100):
            if client.get(f"/api/v1/jobs/{job['job_id']}").json()["status"] in ("done", "failed"):
                break
            time.sleep(0.05)
        client.get(f"/api/v1/documents/{job['document_id']}/recap.xlsx")
        logging.getLogger("zelles.test").info("analysis done")
    _flush()
    kept = (settings.data_dir / "logs" / LOG_FILE).read_text(encoding="utf-8")
    assert "analysis done" in kept
    passages = [line.strip() for line in sample_text.splitlines() if len(line.strip()) >= 20]
    assert len(passages) > 10
    assert [passage for passage in passages if passage in kept] == []


def test_the_file_takes_no_debug_line_and_is_json(tmp_path: Path) -> None:
    configure_logging("DEBUG", folder=tmp_path)
    log = logging.getLogger("zelles.test")
    log.debug("dropped %s = %r", "uw", "1,3 W/m2.K")
    log.warning("group %s failed", "thermal")
    _flush()
    lines = (tmp_path / LOG_FILE).read_text(encoding="utf-8").splitlines()
    assert [json.loads(line)["msg"] for line in lines] == ["group thermal failed"]
    configure_logging()


def test_the_file_can_be_turned_off(settings: Settings) -> None:
    with TestClient(
        create_app(settings.model_copy(update={"log_file": False})), headers=SIGNED_IN
    ) as client:
        assert client.get("/health").status_code == 200
    assert not (settings.data_dir / "logs").exists()
