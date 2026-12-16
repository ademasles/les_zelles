"""The new interface is served at /next/ by the same app, under the same rules."""

from __future__ import annotations

import re
from pathlib import Path

from fastapi.testclient import TestClient

from tests.conftest import SERVER_KEY
from zelles.api.app import create_app
from zelles.config import Settings

NEXT = Path(__file__).parents[1] / "src" / "zelles" / "web" / "static" / "next"


def test_the_new_interface_is_served_with_its_files(tmp_path: Path) -> None:
    settings = Settings(
        data_dir=tmp_path, llm_model="none", embedding_model="none", api_key=SERVER_KEY
    )
    with TestClient(create_app(settings)) as client:
        page = client.get("/next/")
        assert page.status_code == 200
        assert "default-src 'self'" in page.headers["content-security-policy"]
        # no inline script or style: the policy would block them
        assert "<script>" not in page.text and "<style" not in page.text
        files = re.findall(r'(?:src|href)="(/next/assets/[^"]+)"', page.text)
        assert any(f.endswith(".js") for f in files) and any(f.endswith(".css") for f in files)
        for file in files:
            assert client.get(file).status_code == 200


def test_the_built_files_hold_no_outside_address() -> None:
    # fonts and icons are shipped with the app; nothing is fetched from elsewhere
    for built in NEXT.rglob("*"):
        if built.suffix in {".js", ".css", ".html"}:
            text = built.read_text(encoding="utf-8")
            assert not re.search(r"(?:url\(|src=|href=)[\"']?https?://", text), built.name
