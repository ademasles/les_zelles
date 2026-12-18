import io
import json
import time
import zipfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from tests.conftest import SERVER_KEY, SIGNED_IN
from zeal.api.app import create_app
from zeal.config import Settings
from zeal.storage.db import DocumentRow, JobRow, ReviewRow
from zeal.storage.workspace import Workspace


@pytest.fixture
def client(settings: Settings):  # type: ignore[no-untyped-def]
    with TestClient(create_app(settings), headers=SIGNED_IN) as c:
        yield c


def _wait(client: TestClient, job_id: str) -> dict[str, object]:
    for _ in range(100):
        job = client.get(f"/api/v1/jobs/{job_id}").json()
        if job["status"] in ("done", "failed"):
            return job
        time.sleep(0.05)
    raise AssertionError("job did not finish")


def test_full_flow(client: TestClient, sample_bytes: bytes, sample_pdf: bytes) -> None:
    assert client.get("/health").json()["status"] == "ok"
    info = client.get("/api/v1/info").json()
    assert info["llm"] == "rules" and info["sends_text_to"] == []

    res = client.post(
        "/api/v1/documents", files={"file": ("cctp.pdf", sample_pdf, "application/pdf")}
    )
    assert res.status_code == 202
    body = res.json()
    assert _wait(client, body["job_id"])["status"] == "done"
    doc_id = body["document_id"]

    again = client.post(
        "/api/v1/documents", files={"file": ("cctp.pdf", sample_pdf, "application/pdf")}
    )
    assert again.status_code == 200 and again.json()["cached"] is True

    detail = client.get(f"/api/v1/documents/{doc_id}").json()
    assert detail["paginated"] is True
    assert detail["sheet"]["title"].startswith("Construction de 24 logements collectifs")
    listed = client.get("/api/v1/documents").json()
    assert listed[0]["title"] == detail["sheet"]["title"]
    reqs = detail["sheet"]["requirements"]
    uw = next(r for r in reqs if r["field"] == "uw")
    assert uw["citation"]["page"] >= 1

    png = client.get(
        f"/api/v1/documents/{doc_id}/pages/{uw['citation']['page']}.png",
        params={"chunk_id": uw["citation"]["chunk_id"], "quote": uw["citation"]["quote"]},
    )
    assert png.status_code == 200 and png.content.startswith(b"\x89PNG")

    xlsx = client.get(f"/api/v1/documents/{doc_id}/export.xlsx")
    recap = client.get(f"/api/v1/documents/{doc_id}/recap.xlsx")
    assert recap.status_code == 200
    assert recap.content[:2] == b"PK"
    assert "_recap.xlsx" in recap.headers["content-disposition"]
    from .test_dpgf import DPGF

    priced = client.post(
        f"/api/v1/documents/{doc_id}/recap.xlsx", files={"dpgf": ("dpgf.xlsx", DPGF)}
    )
    assert priced.status_code == 200
    assert "DPGF" in load_workbook(io.BytesIO(priced.content)).sheetnames
    damaged = client.post(
        f"/api/v1/documents/{doc_id}/recap.xlsx", files={"dpgf": ("dpgf.xls", b"\xd0\xcf")}
    )
    assert damaged.status_code == 422 and "could not read" in damaged.json()["detail"]
    other = client.post(
        f"/api/v1/documents/{doc_id}/recap.xlsx", files={"dpgf": ("dpgf.ods", b"PK")}
    )
    assert other.status_code == 415 and ".xls" in other.json()["detail"]
    assert xlsx.status_code == 200 and xlsx.content[:2] == b"PK"
    assert "field,label" in client.get(f"/api/v1/documents/{doc_id}/export.csv").text.replace(
        "category,", ""
    )

    answer = client.post(
        f"/api/v1/documents/{doc_id}/ask", json={"question": "volets roulants manoeuvre"}
    ).json()
    assert answer["found"] and answer["citations"]

    graph = client.get(f"/api/v1/documents/{doc_id}/graph").json()
    assert graph["nodes"] and graph["links"]
    assert client.get(f"/api/v1/documents/{doc_id}/clarifications").status_code == 200
    tool = client.post("/api/v1/tools/find_conflicts", json={"document_id": doc_id})
    assert tool.status_code == 200
    fb = client.post(
        f"/api/v1/documents/{doc_id}/feedback",
        json={"field": "uw", "value": "1,3", "verdict": "correct"},
    )
    assert fb.status_code == 201
    assert client.post("/api/v1/agent", json={"question": "Quel Uw ?"}).status_code == 409
    assert client.get("/").status_code == 200


def test_rejects_bad_uploads(client: TestClient) -> None:
    res = client.post(
        "/api/v1/documents", files={"file": ("x.exe", b"MZ\x90\x00", "application/octet-stream")}
    )
    assert res.status_code == 415
    assert client.get("/api/v1/documents/../../etc").status_code == 404
    assert client.get("/api/v1/documents/0123456789abcdef").status_code == 404


def test_a_refusal_is_worded_in_the_language_asked(client: TestClient) -> None:
    files = {"file": ("plan.dwg", b"AC1032", "application/octet-stream")}
    english = client.post("/api/v1/documents", files=files)
    assert english.json()["detail"] == "unsupported file type: 'plan.dwg'"
    french = client.post(
        "/api/v1/documents", files=files, headers={"Accept-Language": "fr-FR,fr;q=0.9,en;q=0.8"}
    )
    assert (french.status_code, french.json()["detail"]) == (
        415,
        "type de fichier non pris en charge\u00a0: 'plan.dwg'",
    )
    missing = client.get("/api/v1/documents/0123456789abcdef/recap", params={"lang": "fr"})
    assert missing.json()["detail"] == "document introuvable ou pas encore analysé"
    # the language the browser says is enough
    other = client.get("/api/v1/jobs/nope", headers={"Accept-Language": "fr"})
    assert other.json()["detail"] == "tâche introuvable"


def test_api_key(tmp_path, sample_bytes: bytes) -> None:  # type: ignore[no-untyped-def]
    settings = Settings(data_dir=tmp_path, llm_model="none", api_key="s3cret")
    with TestClient(create_app(settings)) as c:
        assert c.get("/api/v1/documents").status_code == 401
        assert c.get("/api/v1/documents", headers={"X-API-Key": "s3cret"}).status_code == 200
        assert c.get("/health").status_code == 200
        # never from a link, where logs and history would keep it
        assert c.get("/api/v1/documents", params={"api_key": "s3cret"}).status_code == 401


def test_a_browser_session_reads_without_the_key_in_links(tmp_path: Path) -> None:
    from zeal.api.auth import SESSION_COOKIE, sign
    from zeal.storage.users import hash_key

    settings = Settings(data_dir=tmp_path, llm_model="none", api_key="s3cret")
    with TestClient(create_app(settings)) as c:
        assert c.post("/api/v1/session").status_code == 401
        opened = c.post("/api/v1/session", headers={"X-API-Key": "s3cret"})
        assert opened.status_code == 204
        cookie = opened.headers["set-cookie"].lower()
        assert "httponly" in cookie and "samesite=strict" in cookie and "path=/api/v1" in cookie
        assert c.get("/api/v1/documents").status_code == 200  # the cookie opens reads
        upload = c.post("/api/v1/documents", files={"file": ("cctp.md", b"# Lot 05\n")})
        assert upload.status_code == 401  # but never writes
        assert c.delete("/api/v1/session").status_code == 204
        assert c.get("/api/v1/documents").status_code == 401

        forged = sign(b"another secret", "owner", 2**40, hash_key("s3cret"))
        c.cookies.set(SESSION_COOKIE, forged, path="/api/v1")
        assert c.get("/api/v1/documents").status_code == 401
        c.cookies.clear()
        c.cookies.set(SESSION_COOKIE, "owner.1.forged", path="/api/v1")
        assert c.get("/api/v1/documents").status_code == 401


def test_an_expired_session_reads_nothing(tmp_path: Path) -> None:
    from zeal.api.auth import SESSION_COOKIE, sign, workspace_secret
    from zeal.storage.users import hash_key

    settings = Settings(data_dir=tmp_path, llm_model="none", api_key="s3cret")
    with TestClient(create_app(settings)) as c:
        secret, key, now = workspace_secret(tmp_path), hash_key("s3cret"), int(time.time())
        c.cookies.set(SESSION_COOKIE, sign(secret, "owner", now + 60, key), path="/api/v1")
        assert c.get("/api/v1/documents").status_code == 200
        c.cookies.clear()
        c.cookies.set(SESSION_COOKIE, sign(secret, "owner", now - 1, key), path="/api/v1")
        assert c.get("/api/v1/documents").status_code == 401


def test_the_recap_is_reviewed_line_by_line(client: TestClient, sample_bytes: bytes) -> None:
    res = client.post(
        "/api/v1/documents", files={"file": ("cctp.md", sample_bytes, "text/markdown")}
    )
    assert _wait(client, res.json()["job_id"])["status"] == "done"
    doc = res.json()["document_id"]
    draft = client.get(f"/api/v1/documents/{doc}/recap").json()
    assert draft["counts"]["pasteable"] == 1.0 and draft["counts"]["drafted"] > 0
    rows = [row for section in draft["recap"]["template"]["sections"] for row in section["rows"]]
    column = draft["recap"]["columns"][1]
    index, line = next(
        (i, cell[0]) for i, cell in enumerate(column["cells"]) if cell and not cell[0]["inherited"]
    )
    change = {
        "column": column["title"],
        "row": rows[index]["label"],
        "field": line["field"],
        "action": "remove",
        "value": line["value"],
    }
    assert client.post(f"/api/v1/documents/{doc}/recap/review", json=change).status_code == 201
    reviewed = client.get(f"/api/v1/documents/{doc}/recap").json()
    assert reviewed["counts"]["removed"] == 1
    assert reviewed["recap"]["columns"][1]["cells"][index][0]["review"] == "removed"

    keys = zipfile.ZipFile(
        io.BytesIO(client.get(f"/api/v1/documents/{doc}/recap/keys.zip").content)
    )
    items = json.loads(keys.read("items.draft.json"))["items"]
    own = next(i for i in items if i["heading"] == column["title"])["values"]
    assert {"field": line["field"], "value": line["value"]} not in own

    workbook = load_workbook(io.BytesIO(client.get(f"/api/v1/documents/{doc}/recap.xlsx").content))
    notes = [r[-1].value for r in workbook["Sources"].iter_rows(min_row=2)]
    assert len(notes) == reviewed["counts"]["drafted"] - 1  # the removed line is left out

    no_text = {**change, "action": "edit"}
    assert client.post(f"/api/v1/documents/{doc}/recap/review", json=no_text).status_code == 422
    blank_leave = {**change, "action": "leave", "value": " "}
    assert client.post(f"/api/v1/documents/{doc}/recap/review", json=blank_leave).status_code == 422
    unknown = client.post("/api/v1/documents/0123456789abcdef/recap/review", json=change)
    assert unknown.status_code == 404


def test_lines_to_check_are_offered_and_taken(tmp_path, sample_bytes: bytes) -> None:  # type: ignore[no-untyped-def]
    # every judged rule short of perfect is offered to check
    settings = Settings(
        data_dir=tmp_path / "data",
        llm_model="none",
        embedding_model="none",
        ocr_enabled=False,
        recap_check_below=1.0,
        api_key=SERVER_KEY,
    )
    with TestClient(create_app(settings), headers=SIGNED_IN) as client:
        res = client.post(
            "/api/v1/documents", files={"file": ("cctp.md", sample_bytes, "text/markdown")}
        )
        assert _wait(client, res.json()["job_id"])["status"] == "done"
        doc = res.json()["document_id"]
        draft = client.get(f"/api/v1/documents/{doc}/recap").json()
        assert draft["counts"]["to_check"] > 0
        rows = [r for section in draft["recap"]["template"]["sections"] for r in section["rows"]]
        column, index, line = next(
            (col, i, cell[0])
            for col in draft["recap"]["columns"]
            for i, cell in enumerate(col["to_check"])
            if cell
        )
        # the notes are in the server's language, French unless asked otherwise
        assert line["check"].startswith("sa règle a eu raison")
        english = client.get(f"/api/v1/documents/{doc}/recap", params={"lang": "en"}).json()
        assert english["recap"]["columns"][0]["title"] == draft["recap"]["columns"][0]["title"]
        assert any(
            v["check"].startswith("its rule was right")
            for col in english["recap"]["columns"]
            for cell in col["to_check"]
            for v in cell
        )
        take = {
            "column": column["title"],
            "row": rows[index]["label"],
            "field": line["field"],
            "action": "add",
            "new_value": line["value"],
        }
        assert client.post(f"/api/v1/documents/{doc}/recap/review", json=take).status_code == 201
        reviewed = client.get(f"/api/v1/documents/{doc}/recap").json()
        counts = reviewed["counts"]
        # one line taken, even a general clause the items that inherit it take too
        assert counts["taken"] == 1
        assert counts["to_check"] == draft["counts"]["to_check"] - 1
        book = client.get(f"/api/v1/documents/{doc}/recap.xlsx").content
        workbook = load_workbook(io.BytesIO(book))
        assert workbook.sheetnames[1] == "À vérifier"
        english_book = client.get(f"/api/v1/documents/{doc}/recap.xlsx?lang=en").content
        assert load_workbook(io.BytesIO(english_book)).sheetnames[1] == "To check"
        columns = reviewed["recap"]["columns"]
        general = {
            (v["field"], v["value"])
            for col in columns
            if col["kind"] is None
            for cell in col["to_check"]
            for v in cell
        }
        once = [
            v
            for col in columns
            for cell in col["to_check"]
            for v in cell
            if col["kind"] is None or not (v["inherited"] and (v["field"], v["value"]) in general)
        ]
        # a general clause once, not again on the items it binds
        assert workbook["À vérifier"].max_row == len(once) + 1 == counts["to_check"] + 1


def _analysed(client: TestClient, data: bytes, name: str = "cctp.md") -> str:
    res = client.post("/api/v1/documents", files={"file": (name, data, "text/markdown")})
    assert _wait(client, res.json()["job_id"])["status"] == "done"
    document_id: str = res.json()["document_id"]
    return document_id


def _age(workspace: Workspace, document_id: str, days: float) -> None:
    with workspace.sessions.begin() as session:
        row = session.get(DocumentRow, document_id)
        assert row is not None
        row.created_at = datetime.now(UTC) - timedelta(days=days)


def test_a_document_is_deleted_with_its_files_and_review(
    client: TestClient, settings: Settings, sample_bytes: bytes
) -> None:
    doc = _analysed(client, sample_bytes)
    draft = client.get(f"/api/v1/documents/{doc}/recap").json()
    rows = [row for section in draft["recap"]["template"]["sections"] for row in section["rows"]]
    column = draft["recap"]["columns"][1]
    index, line = next((i, cell[0]) for i, cell in enumerate(column["cells"]) if cell)
    change = {
        "column": column["title"],
        "row": rows[index]["label"],
        "field": line["field"],
        "action": "remove",
        "value": line["value"],
    }
    assert client.post(f"/api/v1/documents/{doc}/recap/review", json=change).status_code == 201
    folder = settings.data_dir / "documents" / doc
    assert folder.exists()

    assert client.delete(f"/api/v1/documents/{doc}").status_code == 204
    assert not folder.exists()
    assert client.get(f"/api/v1/documents/{doc}").status_code == 404
    assert client.get("/api/v1/documents").json() == []
    workspace: Workspace = client.app.state.zeal.workspace  # type: ignore[attr-defined]
    with workspace.sessions() as session:
        for table in (ReviewRow, JobRow):
            assert session.query(table).filter(table.document_id == doc).count() == 0
    assert client.delete(f"/api/v1/documents/{doc}").status_code == 404
    assert client.delete("/api/v1/documents/not-an-id").status_code == 404

    # sent again, it is analysed afresh: nothing of the old review is left
    assert _analysed(client, sample_bytes) == doc
    assert client.get(f"/api/v1/documents/{doc}/recap").json()["counts"]["removed"] == 0


def test_a_document_being_analysed_is_not_deleted(client: TestClient, sample_bytes: bytes) -> None:
    doc = _analysed(client, sample_bytes)
    workspace: Workspace = client.app.state.zeal.workspace  # type: ignore[attr-defined]
    with workspace.sessions.begin() as session:
        session.add(JobRow(id="0" * 32, document_id=doc, status="running"))
    res = client.delete(f"/api/v1/documents/{doc}")
    assert res.status_code == 409 and "analysed" in res.json()["detail"]
    assert workspace.purge(0) == []  # nor by the retention period
    assert client.get(f"/api/v1/documents/{doc}").status_code == 200


def test_documents_past_the_retention_period_are_deleted(
    settings: Settings, sample_bytes: bytes
) -> None:
    with TestClient(create_app(settings), headers=SIGNED_IN) as c:
        old = _analysed(c, sample_bytes)
        new = _analysed(c, sample_bytes + b"\nAutre lot.\n")
        workspace: Workspace = c.app.state.zeal.workspace  # type: ignore[attr-defined]
        _age(workspace, old, 40)
        assert workspace.purge(30, dry_run=True) == [old]
        assert (settings.data_dir / "documents" / old).exists()
        assert workspace.purge(30) == [old]
        assert not (settings.data_dir / "documents" / old).exists()
        assert [d["id"] for d in c.get("/api/v1/documents").json()] == [new]
        _age(workspace, new, 40)

    # with a retention period set, the server deletes them on its own
    with TestClient(
        create_app(settings.model_copy(update={"retention_days": 30})), headers=SIGNED_IN
    ) as c:
        for _ in range(100):
            if not c.get("/api/v1/documents").json():
                break
            time.sleep(0.02)
        assert c.get("/api/v1/documents").json() == []
        assert not (settings.data_dir / "documents" / new).exists()


def test_the_retention_period_must_be_positive(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="greater than 0"):
        Settings(data_dir=tmp_path, retention_days=0)


def test_the_app_speaks_french_unless_asked_for_english(
    client: TestClient, sample_bytes: bytes
) -> None:
    assert client.get("/api/v1/info").json()["lang"] == "fr"
    french = client.get("/api/v1/i18n/fr").json()
    assert french["texts"]["Recap review"] == "Revue du récap"
    assert french["fields"]["uw"] == "Uw (fenêtre)"
    english = client.get("/api/v1/i18n/en").json()
    assert english["texts"] == {} and english["fields"]["uw"] == "Uw (window)"
    assert client.get("/api/v1/i18n/de").status_code == 422

    res = client.post(
        "/api/v1/documents", files={"file": ("cctp.md", sample_bytes, "text/markdown")}
    )
    job = res.json()["job_id"]
    assert _wait(client, job)["status"] == "done"
    for lang, said in (("fr", "Terminé"), ("en", "Done")):
        with client.stream("GET", f"/api/v1/jobs/{job}/events", params={"lang": lang}) as events:
            data = next(line for line in events.iter_lines() if line.startswith("data:"))
        assert json.loads(data.removeprefix("data:"))["message"] == said
