"""A default install offers only what is proven; the rest waits behind the Labs switch."""

from __future__ import annotations

import time

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from tests.conftest import SIGNED_IN
from zelles.api.app import create_app
from zelles.cli import app as cli
from zelles.config import Settings

DOC = "0123456789abcdef"
IN_LABS = [
    ("post", f"/api/v1/documents/{DOC}/ask"),
    ("post", f"/api/v1/documents/{DOC}/check-product"),
    ("get", f"/api/v1/documents/{DOC}/graph"),
    ("get", "/api/v1/tools"),
    ("post", "/api/v1/tools/find_conflicts"),
    ("post", "/api/v1/agent"),
]


def test_labs_is_off_unless_asked() -> None:
    assert Settings().labs is False


@pytest.mark.parametrize(("method", "path"), IN_LABS)
def test_a_labs_feature_is_not_there_by_default(settings: Settings, method: str, path: str) -> None:
    with TestClient(
        create_app(settings.model_copy(update={"labs": False})), headers=SIGNED_IN
    ) as client:
        res = client.request(method, path, json={"question": "Quel Uw ?"})
        assert res.status_code == 404
        assert "ZELLES_LABS" in res.json()["detail"]
        assert client.get("/api/v1/info").json()["labs"] is False


def test_the_proven_features_work_without_labs(settings: Settings, sample_bytes: bytes) -> None:
    with TestClient(
        create_app(settings.model_copy(update={"labs": False})), headers=SIGNED_IN
    ) as client:
        job = client.post(
            "/api/v1/documents", files={"file": ("cctp.md", sample_bytes, "text/markdown")}
        ).json()
        for _ in range(100):
            if client.get(f"/api/v1/jobs/{job['job_id']}").json()["status"] in ("done", "failed"):
                break
            time.sleep(0.05)
        doc = job["document_id"]
        for path in ("", "/recap", "/clarifications", "/recap.xlsx", "/export.json"):
            assert client.get(f"/api/v1/documents/{doc}{path}").status_code == 200, path


def test_labs_on_says_so(settings: Settings) -> None:
    with TestClient(create_app(settings), headers=SIGNED_IN) as client:
        assert client.get("/api/v1/info").json()["labs"] is True
        assert client.get("/api/v1/tools").status_code == 200


def test_the_web_page_hides_the_labs_tabs_until_told(settings: Settings) -> None:
    with TestClient(create_app(settings), headers=SIGNED_IN) as client:
        page = client.get("/").text
    for tab in ("ask", "product", "graph"):
        assert f'data-tab="{tab}" data-labs class="hidden"' in page
    for tab in ("sheet", "recap", "questions"):
        assert f'data-tab="{tab}" data-labs' not in page


def test_the_mcp_server_does_not_start_without_labs() -> None:
    result = CliRunner().invoke(cli, ["mcp"])
    assert result.exit_code == 1
    assert "ZELLES_LABS" in result.output
