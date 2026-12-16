"""The server answers only requests addressed to it, from its own pages."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from tests.conftest import SIGNED_IN
from zelles.api.app import create_app
from zelles.api.security import host_name
from zelles.config import Settings

INFO = "/api/v1/info"


def get(settings: Settings, host: str, origin: str | None = None, **changes: object) -> int:
    headers = {"Host": host} | ({"Origin": origin} if origin is not None else {})
    with TestClient(create_app(settings.model_copy(update=changes)), headers=SIGNED_IN) as client:
        return client.get(INFO, headers=headers).status_code


@pytest.mark.parametrize("host", ["localhost:8000", "127.0.0.1:8000", "[::1]:8000", "LOCALHOST"])
def test_this_machine_s_own_names_are_always_answered(settings: Settings, host: str) -> None:
    assert get(settings, host, allowed_hosts=[]) == 200


@pytest.mark.parametrize("host", ["evil.example", "evil.example:8000", "192.168.1.20:8000", ""])
def test_a_name_the_server_is_not_known_by_is_refused(settings: Settings, host: str) -> None:
    assert get(settings, host, allowed_hosts=[]) == 400


def test_the_names_set_at_install_are_answered(settings: Settings) -> None:
    hosts = ["Zelles.Intra.Example", "*.agences.example"]
    assert get(settings, "zelles.intra.example", allowed_hosts=hosts) == 200
    assert get(settings, "lyon.agences.example:8443", allowed_hosts=hosts) == 200
    assert get(settings, "agences.example", allowed_hosts=hosts) == 400
    assert get(settings, "evilagences.example", allowed_hosts=hosts) == 400
    assert get(settings, "anything.example", allowed_hosts=["*"]) == 200


def test_a_request_from_another_site_is_refused(settings: Settings) -> None:
    assert get(settings, "localhost:8000", "http://localhost:8000") == 200
    assert get(settings, "localhost:8000", "http://evil.example") == 403
    assert get(settings, "localhost:8000", "http://localhost:9000") == 403
    assert get(settings, "localhost:8000", "null") == 403


def test_an_allowed_origin_may_call_the_api(settings: Settings) -> None:
    origins = ["https://outil.example"]
    assert get(settings, "localhost:8000", "https://outil.example", cors_origins=origins) == 200
    assert get(settings, "localhost:8000", "https://autre.example", cors_origins=origins) == 403


def test_a_refused_upload_reaches_no_route(settings: Settings) -> None:
    with TestClient(create_app(settings), headers=SIGNED_IN) as client:
        res = client.post(
            "/api/v1/documents",
            files={"file": ("cctp.txt", b"Lot 06 menuiseries", "text/plain")},
            headers={"Origin": "http://evil.example"},
        )
        assert res.status_code == 403
        assert client.get("/api/v1/documents").json() == []


@pytest.mark.parametrize(
    ("header", "name"),
    [("Example.FR:8000", "example.fr"), ("[::1]:8000", "::1"), ("::1", "::1"), ("a.b", "a.b")],
)
def test_host_name_drops_the_port_and_the_brackets(header: str, name: str) -> None:
    assert host_name(header) == name
