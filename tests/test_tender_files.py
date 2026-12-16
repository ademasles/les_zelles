"""A tender keeps its DPGF beside its CCTP, and lists its files."""

from __future__ import annotations

import time
from pathlib import Path

from fastapi.testclient import TestClient

from tests.conftest import SERVER_KEY, SIGNED_IN
from tests.test_dpgf import DPGF
from zelles.api.app import create_app
from zelles.config import Settings

CCTP = """# LOT 02 MENUISERIES EXTERIEURES

## 02.2 Fenêtres PVC

Fenêtres en PVC blanc, double vitrage 4/16/4, Uw ≤ 1,3 W/m².K.

## 02.3 Porte d'entrée P1

Porte d'entrée aluminium, serrure 3 points.
"""


def _client(tmp_path: Path) -> TestClient:
    settings = Settings(
        data_dir=tmp_path, llm_model="none", embedding_model="none",
        ocr_enabled=False, api_key=SERVER_KEY,
    )  # fmt: skip
    return TestClient(create_app(settings), headers=SIGNED_IN)


def _tender(client: TestClient) -> str:
    sent = client.post(
        "/api/v1/documents", files={"file": ("c.md", CCTP.encode(), "text/markdown")}
    )
    for _ in range(100):
        if client.get(f"/api/v1/jobs/{sent.json()['job_id']}").json()["status"] == "done":
            return str(sent.json()["document_id"])
        time.sleep(0.05)
    raise AssertionError("job did not finish")


def test_a_tender_keeps_its_dpgf_and_its_recap_uses_it(tmp_path: Path) -> None:
    with _client(tmp_path) as client:
        doc = _tender(client)
        files = client.get(f"/api/v1/documents/{doc}/files").json()
        assert [f["kind"] for f in files] == ["cctp"]
        assert files[0]["filename"] == "c.md" and files[0]["read"] > 0
        assert client.get(f"/api/v1/documents/{doc}/recap").json()["recap"]["has_dpgf"] is False

        added = client.put(
            f"/api/v1/documents/{doc}/dpgf", files={"file": ("Lot 02 DPGF.xlsx", DPGF)}
        )
        assert added.status_code == 200
        assert added.json()["read"] == 5 and added.json()["added_by"]

        files = client.get(f"/api/v1/documents/{doc}/files").json()
        assert [(f["kind"], f["filename"], f["read"]) for f in files][1] == (
            "dpgf",
            "Lot 02 DPGF.xlsx",
            5,
        )
        assert client.get(f"/api/v1/documents/{doc}/dpgf").content == DPGF
        assert client.get(f"/api/v1/documents/{doc}/recap").json()["recap"]["has_dpgf"] is True

        assert client.delete(f"/api/v1/documents/{doc}/dpgf").status_code == 204
        assert client.get(f"/api/v1/documents/{doc}/dpgf").status_code == 404
        assert client.get(f"/api/v1/documents/{doc}/recap").json()["recap"]["has_dpgf"] is False


def test_a_file_that_is_not_a_dpgf_is_refused_and_nothing_is_kept(tmp_path: Path) -> None:
    with _client(tmp_path) as client:
        doc = _tender(client)
        sent = client.put(
            f"/api/v1/documents/{doc}/dpgf", files={"file": ("plan.pdf", b"%PDF-1.7")}
        )
        assert sent.status_code == 415
        assert [f["kind"] for f in client.get(f"/api/v1/documents/{doc}/files").json()] == ["cctp"]
        broken = client.put(
            f"/api/v1/documents/{doc}/dpgf", files={"file": ("d.xlsx", b"not a zip")}
        )
        assert broken.status_code == 422
        assert (
            client.put(
                "/api/v1/documents/0123456789abcdef/dpgf", files={"file": ("d.xlsx", DPGF)}
            ).status_code
            == 404
        )


def test_the_dpgf_needs_a_signed_in_user(tmp_path: Path) -> None:
    with _client(tmp_path) as client:
        doc = _tender(client)
        anonymous = TestClient(client.app)
        assert (
            anonymous.put(
                f"/api/v1/documents/{doc}/dpgf", files={"file": ("d.xlsx", DPGF)}
            ).status_code
            == 401
        )
        assert anonymous.get(f"/api/v1/documents/{doc}/files").status_code == 401
