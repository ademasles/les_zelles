"""Accounts: a key per person, a role each, and who added or changed what."""

from __future__ import annotations

import re
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from zeal.api.app import create_app
from zeal.api.auth import SESSION_COOKIE, sign, workspace_secret
from zeal.cli import app as cli
from zeal.config import Settings
from zeal.storage.users import KEY_PREFIX, UserError, Users, hash_key
from zeal.storage.workspace import Workspace

DOC = b"# Lot 05 Menuiseries\n\nFenetres en aluminium.\n"


@pytest.fixture
def people(tmp_path: Path) -> Iterator[Users]:
    workspace = Workspace(Settings(data_dir=tmp_path, llm_model="none"))
    yield Users(workspace.sessions)
    workspace.close()


def test_a_key_is_shown_once_and_kept_as_its_hash(people: Users) -> None:
    key = people.add("Élodie")
    assert key.startswith(KEY_PREFIX) and len(key) > 40
    user = people.by_key(key)
    assert user is not None and user.name == "Élodie" and user.role == "member"
    assert user.key_hash == hash_key(key) != key
    assert people.by_key(key + "x") is None


def test_names_are_one_per_person_whatever_their_case(people: Users) -> None:
    people.add("Élodie", "admin")
    with pytest.raises(UserError, match="already a user"):
        people.add("ÉLODIE")
    with pytest.raises(UserError, match="cannot be a user's name"):
        people.add("owner")
    with pytest.raises(UserError, match="cannot be a user's name"):
        people.add("<b>")
    with pytest.raises(UserError, match="no user named"):
        people.revoke("Marc")


def test_revoking_stops_a_key_and_a_new_key_brings_the_user_back(people: Users) -> None:
    old = people.add("Marc")
    people.revoke("MARC")
    assert people.by_key(old) is None
    assert people.any_user()  # a revoked user still closes the server
    new = people.new_key("Marc")
    assert people.by_key(old) is None
    user = people.by_key(new)
    assert user is not None and people.by_id(user.id) == user
    assert [u["name"] for u in people.listing()] == ["Marc"]


def _server(tmp_path: Path, api_key: str | None = None) -> TestClient:
    return TestClient(create_app(Settings(data_dir=tmp_path, llm_model="none", api_key=api_key)))


def test_each_person_signs_in_with_their_own_key(tmp_path: Path) -> None:
    with _server(tmp_path, "s3cret") as c:
        people: Users = c.app.state.zeal.auth.users  # type: ignore[attr-defined]
        key = people.add("Élodie")
        assert c.get("/api/v1/me").status_code == 401
        me = c.get("/api/v1/me", headers={"X-API-Key": key}).json()
        assert me == {"name": "Élodie", "role": "member", "open": False}
        owner = c.get("/api/v1/me", headers={"X-API-Key": "s3cret"}).json()
        assert owner == {"name": "owner", "role": "admin", "open": False}
        people.revoke("Élodie")
        assert c.get("/api/v1/me", headers={"X-API-Key": key}).status_code == 401


def test_a_server_with_no_key_adds_a_first_admin(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with _server(tmp_path) as c:
        printed = capsys.readouterr().err
        key = re.search(r"Key: (zk_\S+)", printed)
        assert key is not None, printed
        assert c.get("/api/v1/documents").status_code == 401  # sign-in is always on
        me = c.get("/api/v1/me", headers={"X-API-Key": key[1]}).json()
        assert me == {"name": "admin", "role": "admin", "open": False}
        people: Users = c.app.state.zeal.auth.users  # type: ignore[attr-defined]
        people.revoke("admin")  # revoking everyone does not open it again
        assert c.get("/api/v1/documents").status_code == 401
    with _server(tmp_path) as c:  # nor does the next start add another administrator
        assert "Key:" not in capsys.readouterr().err
        assert [u["name"] for u in people.listing()] == ["admin"]
    log = (tmp_path / "logs" / "zeal.log").read_text(encoding="utf-8")
    assert key[1] not in log  # the key goes to the console only


def test_a_server_with_its_own_key_adds_no_one(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with _server(tmp_path, "s3cret") as c:
        assert "Key:" not in capsys.readouterr().err
        assert not c.app.state.zeal.auth.users.any_user()  # type: ignore[attr-defined]


def test_a_session_ends_with_its_holders_key(tmp_path: Path) -> None:
    with _server(tmp_path, "s3cret") as c:
        people: Users = c.app.state.zeal.auth.users  # type: ignore[attr-defined]
        key = people.add("Élodie")
        assert c.post("/api/v1/session", headers={"X-API-Key": key}).status_code == 204
        assert c.get("/api/v1/me").json()["name"] == "Élodie"  # the cookie reads
        people.new_key("Élodie")
        assert c.get("/api/v1/me").status_code == 401
        # a cookie names its holder: it cannot be turned into another's
        secret = workspace_secret(tmp_path)
        user = people.by_key(people.new_key("Élodie"))
        assert user is not None
        forged = sign(secret, "owner", int(time.time()) + 60, user.key_hash)
        c.cookies.set(SESSION_COOKIE, forged, path="/api/v1")
        assert c.get("/api/v1/me").status_code == 401


def test_only_an_administrator_deletes_a_document(tmp_path: Path) -> None:
    with _server(tmp_path, "s3cret") as c:
        people: Users = c.app.state.zeal.auth.users  # type: ignore[attr-defined]
        member = {"X-API-Key": people.add("Élodie")}
        admin = {"X-API-Key": people.add("Marc", "admin")}
        added = c.post("/api/v1/documents", files={"file": ("cctp.md", DOC)}, headers=member)
        doc = added.json()["document_id"]
        _wait(c, added.json()["job_id"], member)
        assert c.delete(f"/api/v1/documents/{doc}", headers=member).status_code == 403
        assert c.delete(f"/api/v1/documents/{doc}", headers=admin).status_code == 204


def test_an_administrator_manages_people_from_the_api(tmp_path: Path) -> None:
    with _server(tmp_path, "s3cret") as c:
        people: Users = c.app.state.zeal.auth.users  # type: ignore[attr-defined]
        member = {"X-API-Key": people.add("Élodie")}
        admin = {"X-API-Key": people.add("Marc", "admin")}
        assert c.get("/api/v1/users", headers=member).status_code == 403
        assert c.post("/api/v1/users", json={"name": "Léa"}, headers=member).status_code == 403
        added = c.post("/api/v1/users", json={"name": "Léa"}, headers=admin)
        assert added.status_code == 201
        key = {"X-API-Key": added.json()["key"]}
        assert c.get("/api/v1/me", headers=key).json()["name"] == "Léa"
        again = c.post("/api/v1/users", json={"name": "léa"}, headers=admin)
        assert again.status_code == 422 and "already a user" in again.json()["detail"]
        names = [u["name"] for u in c.get("/api/v1/users", headers=admin).json()]
        assert names == sorted(names) and "Léa" in names
        assert c.delete("/api/v1/users/Marc", headers=admin).status_code == 409  # not oneself
        assert c.delete("/api/v1/users/Léa", headers=admin).status_code == 204
        assert c.get("/api/v1/me", headers=key).status_code == 401
        fresh = c.post("/api/v1/users/Léa/key", headers=admin)
        assert c.get("/api/v1/me", headers={"X-API-Key": fresh.json()["key"]}).status_code == 200
        assert c.delete("/api/v1/users/Nobody", headers=admin).status_code == 404


def test_the_names_of_who_added_and_changed_are_kept(tmp_path: Path) -> None:
    with _server(tmp_path, "s3cret") as c:
        people: Users = c.app.state.zeal.auth.users  # type: ignore[attr-defined]
        member = {"X-API-Key": people.add("Élodie")}
        added = c.post("/api/v1/documents", files={"file": ("cctp.md", DOC)}, headers=member)
        doc = added.json()["document_id"]
        _wait(c, added.json()["job_id"], member)
        (listed,) = c.get("/api/v1/documents", headers=member).json()
        assert listed["added_by"] == "Élodie"
        change = {
            "column": "General",
            "row": "Colour",
            "field": "color",
            "action": "add",
            "new_value": "RAL 7016",
            "by": "Marc",  # the server says who, not the request
        }
        made = c.post(f"/api/v1/documents/{doc}/recap/review", json=change, headers=member)
        assert made.status_code == 201, made.text
        changes = c.get(f"/api/v1/documents/{doc}/recap/changes", headers=member).json()
        assert [(ch["new_value"], ch["by"]) for ch in changes] == [("RAL 7016", "Élodie")]
        people.revoke("Élodie")  # the name stays on what they did
        owner = {"X-API-Key": "s3cret"}
        (listed,) = c.get("/api/v1/documents", headers=owner).json()
        assert listed["added_by"] == "Élodie"


def test_the_users_commands_print_a_key_once(tmp_path: Path) -> None:
    runner = CliRunner()
    where = ["--data-dir", str(tmp_path)]
    added = runner.invoke(cli, ["users", "add", "Élodie", "--admin", *where])
    assert added.exit_code == 0, added.output
    key = added.output.strip().splitlines()[-1]
    assert key.startswith(KEY_PREFIX)
    assert runner.invoke(cli, ["users", "add", "élodie", *where]).exit_code != 0
    listed = runner.invoke(cli, ["users", "list", *where])
    assert "Élodie" in listed.output and "admin" in listed.output and key not in listed.output
    assert runner.invoke(cli, ["users", "revoke", "ÉLODIE", *where]).exit_code == 0
    again = runner.invoke(cli, ["users", "key", "Élodie", *where])
    assert again.exit_code == 0 and again.output.strip().splitlines()[-1] != key


def _wait(c: TestClient, job_id: str, headers: dict[str, str]) -> None:
    for _ in range(200):
        if c.get(f"/api/v1/jobs/{job_id}", headers=headers).json()["status"] in ("done", "failed"):
            return
        time.sleep(0.05)
    raise AssertionError("the analysis did not end")
