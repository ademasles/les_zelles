"""Every response carries the security headers; API answers are not kept by the browser."""

from __future__ import annotations

from fastapi.testclient import TestClient
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import PlainTextResponse
from starlette.routing import Route

from tests.conftest import SIGNED_IN
from zelles.api.app import create_app
from zelles.api.security import CONTENT_SECURITY_POLICY, SecurityHeaders
from zelles.config import Settings


def test_the_web_ui_and_the_api_send_the_security_headers(settings: Settings) -> None:
    with TestClient(create_app(settings), headers=SIGNED_IN) as client:
        page = client.get("/")
        info = client.get("/api/v1/info")
        docs = client.get("/docs")
        missing = client.get("/api/v1/documents/0123456789abcdef")
    for res in (page, info, docs, missing):
        assert res.headers["x-content-type-options"] == "nosniff"
        assert res.headers["x-frame-options"] == "DENY"
        assert res.headers["referrer-policy"] == "no-referrer"
    assert page.headers["content-security-policy"] == CONTENT_SECURITY_POLICY
    assert "content-security-policy" not in docs.headers  # Swagger UI comes from a CDN
    assert info.headers["cache-control"] == missing.headers["cache-control"] == "no-store"
    assert "no-store" not in page.headers.get("cache-control", "")


def test_a_response_keeps_the_headers_it_sets_itself() -> None:
    async def own(request: Request) -> PlainTextResponse:
        return PlainTextResponse(
            "", headers={"Cache-Control": "max-age=60", "Content-Security-Policy": "sandbox"}
        )

    app = Starlette(routes=[Route("/api/v1/own", own)])
    app.add_middleware(SecurityHeaders)
    res = TestClient(app).get("/api/v1/own")
    assert res.headers["cache-control"] == "max-age=60"
    assert res.headers["content-security-policy"] == "sandbox"
    assert res.headers["x-content-type-options"] == "nosniff"
