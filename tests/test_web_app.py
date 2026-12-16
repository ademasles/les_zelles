"""The interface is served at / by the same app, under the same rules; the previous page
stays at /classic/ for one release."""

from __future__ import annotations

import re
from pathlib import Path

from fastapi.testclient import TestClient

from tests.conftest import SERVER_KEY
from zeal.api.app import create_app
from zeal.config import Settings

BUILT = Path(__file__).parents[1] / "src" / "zeal" / "web" / "static" / "app"


def test_the_interface_is_served_with_its_files(tmp_path: Path) -> None:
    settings = Settings(
        data_dir=tmp_path, llm_model="none", embedding_model="none", api_key=SERVER_KEY
    )
    with TestClient(create_app(settings)) as client:
        page = client.get("/")
        assert page.status_code == 200
        assert "default-src 'self'" in page.headers["content-security-policy"]
        # no inline script or style: the policy would block them
        assert "<script>" not in page.text and "<style" not in page.text
        files = re.findall(r'(?:src|href)="(/assets/[^"]+)"', page.text)
        assert any(f.endswith(".js") for f in files) and any(f.endswith(".css") for f in files)
        for file in files:
            assert client.get(file).status_code == 200


def test_the_built_files_hold_no_outside_address() -> None:
    # fonts and icons are shipped with the app; nothing is fetched from elsewhere
    for built in BUILT.rglob("*"):
        if built.suffix in {".js", ".css", ".html"}:
            text = built.read_text(encoding="utf-8")
            assert not re.search(r"(?:url\(|src=|href=)[\"']?https?://", text), built.name


def test_the_previous_page_and_old_links_still_work(tmp_path: Path) -> None:
    settings = Settings(
        data_dir=tmp_path, llm_model="none", embedding_model="none", api_key=SERVER_KEY
    )
    with TestClient(create_app(settings), follow_redirects=False) as client:
        classic = client.get("/classic/")
        assert classic.status_code == 200 and "app.js" in classic.text
        assert client.get("/classic/app.js").status_code == 200
        for old in ("/next", "/next/", "/next/index.html"):
            moved = client.get(old)
            assert moved.status_code == 301 and moved.headers["location"] == "/"
        assert client.get("/handover.css").headers["content-type"].startswith("text/css")
