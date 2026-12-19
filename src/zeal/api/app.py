"""HTTP API (FastAPI) and the bundled web UI."""

import asyncio
import contextlib
import datetime
import json
import logging
import sys
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path, PurePosixPath
from typing import Annotated, Any, Literal
from urllib.parse import quote as url_quote

from fastapi import Depends, FastAPI, File, HTTPException, Query, Request, UploadFile, status
from fastapi.exception_handlers import http_exception_handler
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import (
    FileResponse,
    HTMLResponse,
    JSONResponse,
    RedirectResponse,
    Response,
)
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sse_starlette.sse import EventSourceResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from zeal import __version__
from zeal.agent.loop import Agent, AgentResult
from zeal.agent.tools import ToolContext, ToolError, ToolRegistry
from zeal.api.auth import (
    OPEN,
    SESSION_COOKIE,
    SESSION_S,
    Authenticator,
    Principal,
    first_admin,
    workspace_secret,
)
from zeal.api.security import SameSiteRequests, SecurityHeaders
from zeal.asbestos import read_tender_surveys
from zeal.config import Settings, get_settings
from zeal.domain.dpgf import DpgfLine
from zeal.domain.spec import FIELD_CATALOG
from zeal.drops import DropRules
from zeal.drops import check as check_drops
from zeal.exports import to_csv, to_xlsx
from zeal.extraction.confidence import rules_to_check
from zeal.handover import (
    Handover,
    choose_form,
    fill_form,
    handover_html,
    handover_in,
    load_forms,
)
from zeal.i18n import LANGS, Lang, reword, reword_note, tr
from zeal.i18n.fr import FRENCH
from zeal.ingest.dce import DceError, Kind, Limits, first_page, rules_pages, sort, unpack
from zeal.ingest.dpgf import DpgfTooLargeError, read_dpgf
from zeal.ingest.parsers import UnsupportedDocumentError, ocr_engine, sniff_media_type
from zeal.insights import ProductSpec, clarification_questions, compare_product
from zeal.jobs.runner import JobManager
from zeal.llm.registry import create_embedder, create_llm, text_destinations
from zeal.observability import configure_logging
from zeal.pipeline import document_id_for
from zeal.qa import Answer, answer_question
from zeal.recap import draft_for, load_templates, recap_to_xlsx
from zeal.rendering import highlight_boxes, render_page
from zeal.review import ReviewAction, ReviewedRecap, in_language, keys_zip, review_recap
from zeal.storage.company import CompanySettings
from zeal.storage.db import FeedbackRow
from zeal.storage.users import UserError, Users
from zeal.storage.workspace import DocumentNotFoundError, LoadedDocument, Workspace
from zeal.summary import scan_folder, summarise
from zeal.terms import read_tender

STATIC_DIR = Path(__file__).resolve().parent.parent / "web" / "static"
PURGE_EVERY_S = 3600.0
log = logging.getLogger(__name__)


class State:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.llm = create_llm(settings.llm_model, settings)
        self.embedder = create_embedder(settings.embedding_model, settings)
        self.workspace = Workspace(settings, embedder=self.embedder)
        server_key = settings.api_key.get_secret_value() if settings.api_key else None
        self.auth = Authenticator(
            server_key, Users(self.workspace.sessions), workspace_secret(settings.data_dir)
        )
        self.company = CompanySettings(self.workspace.sessions)
        self.jobs = JobManager(settings, self.workspace, llm=self.llm, embedder=self.embedder)
        self.tools = ToolRegistry()
        self.tool_ctx = ToolContext(load=self.workspace.load, list_documents=self._list)

    async def _list(self) -> list[dict[str, Any]]:
        return self.workspace.list_documents()


def _first_admin_banner(key: str) -> str:
    return (
        "\n"
        "  Zeal: no one could sign in, so a first administrator was added.\n"
        f"  Name: admin   Key: {key}\n"
        "  The key is shown this once. Keep it in a password manager; the web page asks\n"
        "  for it. Add the others with `zeal users add NAME`; a lost key is replaced\n"
        "  with `zeal users key admin`.\n"
    )


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(
        settings.log_level,
        json_output=settings.log_json,
        folder=settings.data_dir / "logs" if settings.log_file else None,
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        state = State(settings)
        app.state.zeal = state
        key = first_admin(state.auth)
        if key is not None:
            # the console only: the log file must never hold a key
            print(_first_admin_banner(key), file=sys.stderr, flush=True)
        await state.jobs.start()
        purger = (
            asyncio.create_task(_purge_every(state.workspace, settings.retention_days))
            if settings.retention_days
            else None
        )
        try:
            yield
        finally:
            if purger is not None:
                purger.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await purger
            await state.jobs.stop()
            state.workspace.close()
            if state.llm is not None:
                await state.llm.aclose()
            if state.embedder is not None:
                await state.embedder.aclose()

    app = FastAPI(
        title="Zeal",
        version=__version__,
        description="Cited, verified analysis of joinery tender specifications (CCTP).",
        lifespan=lifespan,
    )
    app.add_middleware(SecurityHeaders)
    if settings.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origins,
            allow_methods=["*"],
            allow_headers=["*"],
        )
    # Added last, so it runs first: a refused request reaches no route and no other middleware.
    app.add_middleware(
        SameSiteRequests, hosts=settings.allowed_hosts, origins=settings.cors_origins
    )

    def asked_in(request: Request) -> Lang:
        """The language a refusal is worded in: the request's ``lang``, else the first of its
        Accept-Language; English when it says neither, so a script reads what it always read."""
        said = request.query_params.get("lang") or request.headers.get("accept-language", "")
        first = said.split(",")[0].split(";")[0].strip().lower().split("-")[0]
        return next((lang for lang in LANGS if lang == first), "en")

    @app.exception_handler(StarletteHTTPException)
    async def refused(request: Request, exc: StarletteHTTPException) -> Response:
        if isinstance(exc.detail, str):
            worded = reword(exc.detail, asked_in(request))
            exc = StarletteHTTPException(exc.status_code, worded, exc.headers)
        return await http_exception_handler(request, exc)

    def st(request: Request) -> State:
        state: State = request.app.state.zeal
        return state

    def principal(request: Request) -> Principal:
        """Who calls: a key in the X-API-Key header or, to read, a browser session cookie
        (see zeal.api.auth). The key is never taken from a URL."""
        who = st(request).auth.principal(request)
        if who is None:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid or missing API key")
        return who

    StateDep = Annotated[State, Depends(st)]  # noqa: N806
    Who = Annotated[Principal, Depends(principal)]  # noqa: N806
    api = Depends(principal)
    LangQuery = Annotated[  # noqa: N806
        Lang | None, Query(description="fr or en; the server's ZEAL_LANG when left out")
    ]

    async def load(state: State, document_id: str) -> LoadedDocument:
        try:
            return await state.workspace.load(document_id)
        except DocumentNotFoundError as exc:
            raise HTTPException(404, "document not found or not analysed yet") from exc

    # ------------------------------------------------------------------ meta
    @app.get("/health", tags=["meta"])
    async def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    @app.post("/api/v1/session", tags=["meta"], status_code=204)
    async def open_session(request: Request, state: StateDep, who: Who) -> Response:
        """Set the cookie that lets a browser read without the key in its links."""
        response = Response(status_code=204)
        if who is not OPEN:
            response.set_cookie(
                SESSION_COOKIE,
                state.auth.session(who, time.time()),
                max_age=SESSION_S,
                path="/api/v1",
                secure=request.url.scheme == "https",
                httponly=True,
                samesite="strict",
            )
        return response

    @app.delete("/api/v1/session", tags=["meta"], status_code=204)
    async def close_session() -> Response:
        response = Response(status_code=204)
        response.delete_cookie(SESSION_COOKIE, path="/api/v1", httponly=True, samesite="strict")
        return response

    templates = load_templates(settings.recap_template) if settings.recap_template else []
    forms = load_forms(settings.recap_template) if settings.recap_template else []

    def in_labs() -> None:
        """Features still being proven answer only when the administrator turned Labs on."""
        if not settings.labs:
            raise HTTPException(404, "this feature is in Labs: set ZEAL_LABS=true to use it")

    labs = Depends(in_labs)

    @app.get("/api/v1/me", tags=["meta"])
    async def me(who: Who) -> dict[str, Any]:
        """Who the key or the session signs in as, and what they may do."""
        return {"name": who.name, "role": who.role, "open": who is OPEN}

    # ------------------------------------------------------------------ people
    def admin_only(who: Who) -> Principal:
        if not who.admin:
            raise HTTPException(403, "only an administrator manages people")
        return who

    Admin = Annotated[Principal, Depends(admin_only)]  # noqa: N806

    class NewUser(BaseModel):
        name: str = Field(min_length=1, max_length=64)
        role: Literal["member", "admin"] = "member"

    @app.get("/api/v1/users", tags=["people"])
    async def list_users(state: StateDep, who: Admin) -> list[dict[str, Any]]:
        """The people who may sign in, their role, and when they were added or revoked."""
        return await asyncio.to_thread(state.auth.users.listing)

    @app.post("/api/v1/users", tags=["people"], status_code=201)
    async def add_user(state: StateDep, who: Admin, body: NewUser) -> dict[str, str]:
        """Add a person; their key is in the answer, this once."""
        try:
            key = await asyncio.to_thread(state.auth.users.add, body.name, body.role)
        except UserError as exc:
            raise HTTPException(422, str(exc)) from exc
        return {"name": body.name.strip(), "key": key}

    @app.post("/api/v1/users/{name}/key", tags=["people"])
    async def new_user_key(state: StateDep, who: Admin, name: str) -> dict[str, str]:
        """A new key for a person: the old one and its sessions stop, a revoked person is back."""
        try:
            key = await asyncio.to_thread(state.auth.users.new_key, name)
        except UserError as exc:
            raise HTTPException(404, str(exc)) from exc
        return {"name": name, "key": key}

    @app.delete("/api/v1/users/{name}", tags=["people"], status_code=204)
    async def revoke_user(state: StateDep, who: Admin, name: str) -> Response:
        """Stop a person's key and sessions now; their name stays on what they did."""
        if who.name and who.name.casefold() == name.strip().casefold():
            raise HTTPException(409, "you cannot revoke your own key")
        try:
            await asyncio.to_thread(state.auth.users.revoke, name)
        except UserError as exc:
            raise HTTPException(404, str(exc)) from exc
        return Response(status_code=204)

    # --------------------------------------------------------- company settings
    def settings_admin(who: Who) -> Principal:
        if not who.admin:
            raise HTTPException(403, "only an administrator changes the company's settings")
        return who

    SettingsAdmin = Annotated[Principal, Depends(settings_admin)]  # noqa: N806

    @app.get("/api/v1/settings/drop-rules", tags=["settings"], dependencies=[api])
    async def drop_rules(state: StateDep) -> dict[str, Any]:
        """The company's drop rules, checked on every tender's summary, and their version
        (none until an administrator sets them)."""
        rules, version = await asyncio.to_thread(state.company.drop_rules)
        return {**rules.model_dump(mode="json"), "version": version}

    @app.put("/api/v1/settings/drop-rules", tags=["settings"])
    async def set_drop_rules(
        state: StateDep, who: SettingsAdmin, body: DropRules
    ) -> dict[str, Any]:
        """Replace the drop rules; the earlier version is kept in their history."""
        version = await asyncio.to_thread(state.company.set_drop_rules, body, who.name)
        return {**body.model_dump(mode="json"), "version": version}

    @app.get("/api/v1/settings/drop-rules/history", tags=["settings"])
    async def drop_rules_history(state: StateDep, who: SettingsAdmin) -> list[dict[str, Any]]:
        """Every version of the drop rules, newest first, with who saved it and when."""
        return await asyncio.to_thread(state.company.history)

    @app.get("/api/v1/info", tags=["meta"], dependencies=[api])
    async def info(state: StateDep) -> dict[str, Any]:
        return {
            "version": __version__,
            "llm": state.llm.name if state.llm else "rules",
            "embeddings": state.embedder.name if state.embedder else "none",
            "max_upload_mb": settings.max_upload_mb,
            # hosts outside this computer's network that receive the tender text
            "sends_text_to": text_destinations(settings),
            "lang": settings.lang,
            "handover": bool(forms),
            "labs": settings.labs,
        }

    @app.get("/api/v1/i18n/{lang}", tags=["meta"])
    async def catalogue(lang: Lang) -> dict[str, Any]:
        """What the web app shows in ``lang``: its texts, keyed by their English, and the
        fields' labels. It holds no tender text, so it needs no key."""
        return {
            "lang": lang,
            "texts": FRENCH if lang == "fr" else {},
            "fields": {f.value: tr(info.label, lang) for f, info in FIELD_CATALOG.items()},
            "langs": list(LANGS),
        }

    # ------------------------------------------------------------------ documents
    @app.post("/api/v1/documents", tags=["documents"], status_code=202)
    async def upload(
        state: StateDep,
        who: Who,
        file: Annotated[UploadFile, File()],
        force: Annotated[bool, Query(description="Re-run even if already analysed")] = False,
    ) -> JSONResponse:
        limit = settings.max_upload_mb * 1024 * 1024
        data = await file.read(limit + 1)
        if len(data) > limit:
            raise HTTPException(413, f"file larger than {settings.max_upload_mb} MB")
        filename = Path(file.filename or "document").name
        try:
            media_type = sniff_media_type(data, filename)
        except UnsupportedDocumentError as exc:
            raise HTTPException(415, str(exc)) from exc
        document_id = document_id_for(data)
        if state.workspace.exists(document_id) and not force:
            return JSONResponse(
                {"document_id": document_id, "job_id": None, "cached": True}, status_code=200
            )
        state.workspace.register(document_id, filename, media_type, data, added_by=who.name)
        job_id = state.jobs.submit(document_id)
        return JSONResponse(
            {"document_id": document_id, "job_id": job_id, "cached": False}, status_code=202
        )

    @app.post("/api/v1/tenders", tags=["documents"], status_code=202)
    async def add_tender_folder(
        state: StateDep,
        who: Who,
        files: Annotated[list[UploadFile], File(description="The folder's files, or a zip")],
        cctp: Annotated[
            str | None, Query(description="The CCTP's path, when the folder holds several")
        ] = None,
    ) -> JSONResponse:
        """A tender from its whole folder (DCE): every file sorted by kind, the joinery
        lot's CCTP read as a document, its DPGF kept beside it, the rest kept and listed.

        Each file's name may carry its path in the folder ("Plans/RDC.pdf"); an archive is
        opened, zips inside it too."""
        limit = settings.max_folder_mb * 1024 * 1024
        items: list[tuple[str, bytes]] = []
        total = 0
        for upload in files:
            data = await upload.read(limit + 1 - total)
            total += len(data)
            if total > limit:
                raise HTTPException(413, f"folder larger than {settings.max_folder_mb} MB")
            items.append((upload.filename or "file", data))
        try:
            dce = await asyncio.to_thread(
                lambda: sort(unpack(items, Limits(total_bytes=limit)), first_page, rules_pages)
            )
        except DceError as exc:
            raise HTTPException(413, str(exc)) from exc
        specs = dce.of(Kind.CCTP)
        chosen = next((f for f in dce.files if f.path == cctp), None) if cctp else dce.cctp
        if chosen is None:
            # none named as such: the written pieces that could be it, the unsorted first
            readable = [
                f
                for f in dce.files
                if f.suffix in {".pdf", ".docx", ".md", ".txt"}
                and f.kind
                in {
                    Kind.OTHER,
                    Kind.CCTP_OTHER,
                    Kind.DPGF,
                    Kind.DPGF_OTHER,
                    Kind.CCAP,
                    Kind.RC,
                    Kind.AE,
                }
            ]
            readable.sort(key=lambda f: f.kind is not Kind.OTHER)
            raise HTTPException(
                422,
                {
                    "message": (
                        "no CCTP found in the folder: pick the file that holds it" if not specs else
                        "the folder holds several CCTPs and none names the joinery lot: pick one"
                    ),
                    "cctps": [f.path for f in specs] or [f.path for f in readable[:15]],
                },
            )  # fmt: skip
        try:
            media_type = sniff_media_type(chosen.data, chosen.name)
        except UnsupportedDocumentError as exc:
            raise HTTPException(415, str(exc)) from exc
        chosen.kind, chosen.joinery = Kind.CCTP, True
        for other in specs:
            if other is not chosen and other.kind is Kind.CCTP:
                other.kind = Kind.CCTP_OTHER
        document_id = document_id_for(chosen.data)
        cached = state.workspace.exists(document_id)
        job_id = None
        if not cached:
            state.workspace.register(
                document_id, chosen.name, media_type, chosen.data, added_by=who.name
            )
            job_id = state.jobs.submit(document_id)
        listing = [
            {"path": f.path, "kind": f.kind.value, "lot": f.lot, "joinery": f.joinery,
             "size": len(f.data), "by": f.by, "earlier": f.earlier}
            for f in dce.files
        ]  # fmt: skip
        await asyncio.to_thread(
            state.workspace.keep_folder,
            document_id,
            listing,
            [f.data for f in dce.files],
            dce.lot.to_json() if dce.lot else None,
        )
        price = dce.dpgf
        dpgf_read: int | None = None
        if price is not None:
            try:
                lines = await asyncio.to_thread(read_dpgf, price.data, price.name)
                await asyncio.to_thread(
                    state.workspace.attach_dpgf, document_id, price.name, price.data, by=who.name
                )
                dpgf_read = len(lines)
            except Exception:
                log.warning("the folder's DPGF could not be read", exc_info=True)
        return JSONResponse(
            {
                "document_id": document_id,
                "job_id": job_id,
                "cached": cached,
                "cctp": chosen.path,
                "dpgf": price.path if price is not None and dpgf_read is not None else None,
                "files": listing,
                "skipped": dce.skipped,
            },
            status_code=200 if cached else 202,
        )

    @app.get("/api/v1/documents", tags=["documents"], dependencies=[api])
    async def list_documents(state: StateDep) -> list[dict[str, Any]]:
        return state.workspace.list_documents()

    @app.delete(
        "/api/v1/documents/{document_id}",
        tags=["documents"],
        status_code=204,
        responses={
            403: {"description": "Not an administrator"},
            404: {"description": "No such document"},
            409: {"description": "Analysing"},
        },
    )
    async def delete_document(state: StateDep, who: Who, document_id: str) -> Response:
        """Delete the document's file, analysis, review and jobs, for good: administrators only."""
        if not who.admin:
            raise HTTPException(403, "only an administrator deletes documents")
        try:
            if await asyncio.to_thread(state.workspace.busy, document_id):
                raise HTTPException(409, "the document is being analysed; delete it once that ends")
            found = await asyncio.to_thread(state.workspace.delete, document_id)
        except DocumentNotFoundError as exc:
            raise HTTPException(404, "document not found") from exc
        if not found:
            raise HTTPException(404, "document not found")
        return Response(status_code=204)

    @app.get("/api/v1/documents/{document_id}", tags=["documents"], dependencies=[api])
    async def get_sheet(
        state: StateDep, document_id: str, lang: LangQuery = None
    ) -> dict[str, Any]:
        """The spec sheet; what the check of each value says of it is in ``lang``."""
        doc = await load(state, document_id)
        sheet = doc.sheet.model_dump(mode="json")
        said = lang or settings.lang
        for req in sheet["requirements"]:
            req["notes"] = [reword(note, said) for note in req["notes"]]
        return {
            "sheet": sheet,
            "coverage": round(doc.sheet.coverage(), 3),
            "conflicts": [c.model_dump(mode="json") for c in doc.graph.conflicts()],
            "graph_stats": doc.graph.stats(),
            "paginated": doc.document.is_paginated,
        }

    @app.get(
        "/api/v1/documents/{document_id}/chunks/{chunk_id}", tags=["documents"], dependencies=[api]
    )
    async def get_chunk(state: StateDep, document_id: str, chunk_id: str) -> dict[str, Any]:
        doc = await load(state, document_id)
        for chunk in doc.chunks:
            if chunk.id == chunk_id:
                return {**chunk.model_dump(mode="json"), "locator": chunk.locator()}
        raise HTTPException(404, "chunk not found")

    @app.get("/api/v1/documents/{document_id}/graph", tags=["documents"], dependencies=[api, labs])
    async def get_graph(
        state: StateDep, document_id: str, fmt: Literal["json", "cypher"] = "json"
    ) -> Response:
        doc = await load(state, document_id)
        if fmt == "cypher":
            return Response(doc.graph.to_cypher(), media_type="text/plain; charset=utf-8")
        return JSONResponse(doc.graph.to_node_link())

    @app.get(
        "/api/v1/documents/{document_id}/pages/{page}.png", tags=["documents"], dependencies=[api]
    )
    async def page_image(
        state: StateDep,
        document_id: str,
        page: int,
        chunk_id: str | None = None,
        quote: str | None = None,
    ) -> Response:
        doc = await load(state, document_id)
        pdf = state.workspace.rendition(document_id)
        if pdf is None:
            raise HTTPException(404, "no page rendition for this document")
        boxes = []
        if chunk_id:
            chunk = next((c for c in doc.chunks if c.id == chunk_id), None)
            if chunk is not None:
                boxes = highlight_boxes(doc.document, chunk, quote, page)
        try:
            png = await asyncio.to_thread(render_page, pdf, page, boxes)
        except IndexError as exc:
            raise HTTPException(404, "page out of range") from exc
        return Response(
            png, media_type="image/png", headers={"Cache-Control": "private, max-age=3600"}
        )

    @app.get("/api/v1/documents/{document_id}/original", tags=["documents"], dependencies=[api])
    async def original(state: StateDep, document_id: str) -> FileResponse:
        try:
            folder = state.workspace.path(document_id)
        except DocumentNotFoundError as exc:
            raise HTTPException(404, "not found") from exc
        files = sorted(folder.glob("original.*"))
        if not files:
            raise HTTPException(404, "not found")
        return FileResponse(files[0])

    @app.get("/api/v1/documents/{document_id}/export.{fmt}", tags=["documents"], dependencies=[api])
    async def export(
        state: StateDep, document_id: str, fmt: Literal["json", "csv", "xlsx"]
    ) -> Response:
        doc = await load(state, document_id)
        stem = Path(doc.sheet.filename).stem
        if fmt == "json":
            body, media = doc.sheet.model_dump_json(indent=2).encode(), "application/json"
        elif fmt == "csv":
            body, media = to_csv(doc.sheet).encode("utf-8-sig"), "text/csv"
        else:
            body = await asyncio.to_thread(to_xlsx, doc.sheet)
            media = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        return Response(
            body,
            media_type=media,
            headers={"Content-Disposition": f'attachment; filename="{stem}.{fmt}"'},
        )

    check = rules_to_check(settings.recap_check_below)

    async def stored_dpgf(state: State, document_id: str) -> list[DpgfLine] | None:
        """The priced lines of the DPGF kept with the tender, or None when it has none."""
        kept = await asyncio.to_thread(state.workspace.dpgf, document_id)
        if kept is None:
            return None
        about, data = kept
        return await asyncio.to_thread(read_dpgf, data, about["filename"])

    async def read_upload_dpgf(upload: UploadFile) -> tuple[bytes, list[DpgfLine]]:
        limit = settings.max_upload_mb * 1024 * 1024
        data = await upload.read(limit + 1)
        if len(data) > limit:
            raise HTTPException(413, f"file larger than {settings.max_upload_mb} MB")
        try:
            lines = await asyncio.to_thread(read_dpgf, data, Path(upload.filename or "dpgf").name)
        except DpgfTooLargeError as exc:
            raise HTTPException(413, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(415, str(exc)) from exc
        except Exception as exc:  # a corrupt or password-protected workbook
            raise HTTPException(422, f"could not read the DPGF: {exc}") from exc
        return data, lines

    async def reviewed_recap(
        state: State, document_id: str, dpgf: list[DpgfLine] | None = None
    ) -> ReviewedRecap:
        doc = await load(state, document_id)
        changes = state.workspace.review(document_id)

        if dpgf is None:
            dpgf = await stored_dpgf(state, document_id)

        def build() -> ReviewedRecap:
            return review_recap(draft_for(doc.sheet, doc.chunks, templates, dpgf, check), changes)

        return await asyncio.to_thread(build)

    async def recap_response(
        state: State, document_id: str, lang: Lang | None, dpgf: list[DpgfLine] | None = None
    ) -> Response:
        doc = await load(state, document_id)
        reviewed = await reviewed_recap(state, document_id, dpgf)
        said = lang or settings.lang
        form = choose_form(forms, reviewed.recap)
        handover = fill_form(reviewed.recap, form, doc.chunks, said) if form else None
        body = await asyncio.to_thread(recap_to_xlsx, reviewed.recap, said, handover, doc.sheet)
        stem = Path(reviewed.recap.filename).stem
        return Response(
            body,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="{stem}_recap.xlsx"'},
        )

    @app.get("/api/v1/documents/{document_id}/recap.xlsx", tags=["documents"], dependencies=[api])
    async def recap(state: StateDep, document_id: str, lang: LangQuery = None) -> Response:
        """The technical recap: one column per joinery item, each value with its page.

        It carries the estimator's review: removed lines are left out, edits and added
        lines are in.
        """
        return await recap_response(state, document_id, lang)

    @app.get("/api/v1/documents/{document_id}/handover.html", tags=["recap"], dependencies=[api])
    async def handover_page(
        state: StateDep, document_id: str, lang: LangQuery = None
    ) -> HTMLResponse:
        """The firm's hand-over sheet, its proposed column drafted from the reviewed recap:
        a page to read and print, each mark numbered to its sources."""
        if not forms:
            raise HTTPException(404, "no hand-over sheet is set (ZEAL_RECAP_TEMPLATE)")
        doc = await load(state, document_id)
        reviewed = await reviewed_recap(state, document_id)
        said = lang or settings.lang
        form = choose_form(forms, reviewed.recap)
        assert form is not None
        handover = fill_form(reviewed.recap, form, doc.chunks, said)
        return HTMLResponse(handover_html(handover, said))

    @app.get("/api/v1/documents/{document_id}/handover", tags=["recap"], dependencies=[api])
    async def handover_sheet(state: StateDep, document_id: str, lang: LangQuery = None) -> Handover:
        """The firm's hand-over sheet as data: its rows, the proposed column drafted from
        the reviewed recap, and each mark's values with their pages and passages."""
        if not forms:
            raise HTTPException(404, "no hand-over sheet is set (ZEAL_RECAP_TEMPLATE)")
        doc = await load(state, document_id)
        reviewed = await reviewed_recap(state, document_id)
        said = lang or settings.lang
        form = choose_form(forms, reviewed.recap)
        assert form is not None
        return handover_in(fill_form(reviewed.recap, form, doc.chunks, said), said)

    @app.get("/api/v1/documents/{document_id}/recap", tags=["recap"], dependencies=[api])
    async def recap_review(
        state: StateDep, document_id: str, lang: LangQuery = None
    ) -> ReviewedRecap:
        """The drafted recap with the estimator's changes, and how much of the draft they kept.

        Its questions and notes are in ``lang``; rows, columns and values are as the draft
        and the review name them."""
        return in_language(await reviewed_recap(state, document_id), lang or settings.lang)

    @app.get("/api/v1/documents/{document_id}/recap/changes", tags=["recap"], dependencies=[api])
    async def recap_changes(state: StateDep, document_id: str) -> list[ReviewAction]:
        """Every change made to the recap, in order, with when and by whom."""
        if not state.workspace.exists(document_id):
            raise HTTPException(404, "document not found")
        return await asyncio.to_thread(state.workspace.review, document_id)

    @app.post("/api/v1/documents/{document_id}/recap/review", tags=["recap"], status_code=201)
    async def review_line(
        state: StateDep, who: Who, document_id: str, change: ReviewAction
    ) -> dict[str, str]:
        """Record one change to a recap line: edit, remove, restore or add; or leave out a
        line to check, which restore offers again."""
        if not state.workspace.exists(document_id):
            raise HTTPException(404, "document not found")
        if change.action in ("edit", "add") and not (change.new_value or "").strip():
            raise HTTPException(422, "an edited or added line needs its text")
        if change.action == "leave" and not change.value.strip():
            raise HTTPException(422, "a line left out needs its text")
        state.workspace.add_review(document_id, change, by=who.name)
        return {"status": "saved"}

    @app.get("/api/v1/documents/{document_id}/recap/keys.zip", tags=["recap"], dependencies=[api])
    async def review_keys(state: StateDep, document_id: str) -> Response:
        """The reviewed lines as draft keys: expected.draft.json and items.draft.json."""
        reviewed = await reviewed_recap(state, document_id)
        stem = Path(reviewed.recap.filename).stem
        return Response(
            await asyncio.to_thread(keys_zip, reviewed),
            media_type="application/zip",
            headers={"Content-Disposition": f'attachment; filename="{stem}_keys.zip"'},
        )

    @app.post("/api/v1/documents/{document_id}/recap.xlsx", tags=["documents"], dependencies=[api])
    async def recap_with_dpgf(
        state: StateDep,
        document_id: str,
        dpgf: Annotated[UploadFile, File()],
        lang: LangQuery = None,
    ) -> Response:
        """The recap with a DPGF (.xlsx) sent with the request, without keeping it."""
        _, lines = await read_upload_dpgf(dpgf)
        return await recap_response(state, document_id, lang, lines)

    # ------------------------------------------------------------------ the tender's files
    @app.get("/api/v1/documents/{document_id}/files", tags=["documents"], dependencies=[api])
    async def tender_files(state: StateDep, document_id: str) -> list[dict[str, Any]]:
        """The tender's files, each with its kind and what was read from it."""
        doc = await load(state, document_id)
        try:
            folder = state.workspace.path(document_id)
        except DocumentNotFoundError as exc:
            raise HTTPException(404, "document not found") from exc
        originals = sorted(folder.glob("original.*"))
        files: list[dict[str, Any]] = [
            {
                "kind": "cctp",
                "filename": doc.sheet.filename,
                "size": originals[0].stat().st_size if originals else None,
                "pages": doc.document.page_count,
                "read": len(doc.sheet.requirements),
                "url": f"/api/v1/documents/{document_id}/original",
            }
        ]
        kept = await asyncio.to_thread(state.workspace.dpgf, document_id)
        if kept is not None:
            about, data = kept
            try:
                lines: int | None = len(await asyncio.to_thread(read_dpgf, data, about["filename"]))
            except Exception:  # read when added; a later reader may refuse it
                lines = None
            files.append(
                {
                    "kind": "dpgf",
                    "filename": about["filename"],
                    "size": about["size"],
                    "read": lines,
                    "added_by": about.get("added_by"),
                    "added_at": about.get("added_at"),
                    "url": f"/api/v1/documents/{document_id}/dpgf",
                }
            )
        folder_files = await asyncio.to_thread(state.workspace.folder_files, document_id)
        taken = {files[0]["filename"], *(f["filename"] for f in files[1:])}
        for n, f in enumerate(folder_files):
            name = PurePosixPath(f["path"]).name
            if f["kind"] in {"cctp", "dpgf"} and name in taken:
                continue
            files.append(
                {
                    "kind": f["kind"],
                    "filename": name,
                    "path": f["path"],
                    "size": f["size"],
                    "lot": f.get("lot"),
                    "earlier": bool(f.get("earlier")),
                    "read": None,
                    "url": f"/api/v1/documents/{document_id}/folder/{n}",
                }
            )
        return files

    @app.get("/api/v1/documents/{document_id}/asbestos", tags=["documents"], dependencies=[api])
    async def tender_asbestos(state: StateDep, document_id: str) -> dict[str, Any]:
        """The pages of the tender's asbestos surveys to read: their conclusions, and every
        page that finds asbestos in a material the joinery lot touches, each with its
        passage. It never says a building holds no asbestos."""
        try:
            if not state.workspace.path(document_id).is_dir():
                raise HTTPException(404, "not found")
            found = await asyncio.to_thread(state.workspace.asbestos, document_id)
            reading = state.jobs.surveying.get(document_id)
            if found is None and reading is not None:
                # read after the tender's job: wait for that reading rather than start one
                await asyncio.shield(reading)
                found = await asyncio.to_thread(state.workspace.asbestos, document_id)
            if found is None:
                found = await asyncio.to_thread(
                    read_tender_surveys, state.workspace, document_id, settings
                )
        except DocumentNotFoundError as exc:
            raise HTTPException(404, "not found") from exc
        return found

    @app.get("/api/v1/documents/{document_id}/terms", tags=["documents"], dependencies=[api])
    async def tender_terms(state: StateDep, document_id: str) -> dict[str, Any]:
        """The consultation rules' and contract's terms (deadline, visit, criteria,
        qualifications, variants, durations, penalty, price form…), each with its passage,
        page and file; read from the tender's folder the first time they are asked for."""
        try:
            # read from the folder, so before the CCTP's own analysis ends too
            if not state.workspace.path(document_id).is_dir():
                raise HTTPException(404, "not found")
            found = await asyncio.to_thread(state.workspace.terms, document_id)
            if found is None:
                found = await asyncio.to_thread(read_tender, state.workspace, document_id, settings)
        except DocumentNotFoundError as exc:
            raise HTTPException(404, "not found") from exc
        return found

    @app.get("/api/v1/documents/{document_id}/summary", tags=["documents"], dependencies=[api])
    async def tender_summary(state: StateDep, document_id: str) -> dict[str, Any]:
        """The go/no-go summary: the joinery lot and where the works are, the frame
        materials and how much joinery the lot holds, the consultation's dates and terms,
        the asbestos surveys' pages on joinery, and what the folder holds, lacks or gives no
        text to read; each fact with its passage, page and file. A part still being read is
        named in ``pending``: ask again to see it. ``drops`` checks the company's drop
        rules on it, the broken ones first."""
        ws = state.workspace
        try:
            if not ws.path(document_id).is_dir():
                raise HTTPException(404, "not found")
            busy = await asyncio.to_thread(ws.busy, document_id)
            pending: list[str] = []
            try:
                doc: LoadedDocument | None = await ws.load(document_id)
            except DocumentNotFoundError:
                doc = None
                if busy:
                    pending.append("cctp")
            listing = await asyncio.to_thread(ws.folder_files, document_id)
            terms = await asyncio.to_thread(ws.terms, document_id)
            if terms is None and busy:
                pending.append("terms")  # read once the CCTP is
            elif terms is None:
                terms = await asyncio.to_thread(read_tender, ws, document_id, settings)
            asbestos = await asyncio.to_thread(ws.asbestos, document_id)
            if asbestos is None and listing:
                pending.append("asbestos")  # slow (OCR): never waited for here
                if not busy:
                    state.jobs.read_surveys_later(document_id)
            scans = await asyncio.to_thread(ws.scans, document_id)
            if scans is None and listing:

                def look() -> list[dict[str, Any]]:
                    found = scan_folder(
                        (f["path"], f["kind"], ws.folder_file(document_id, n) or b"")
                        for n, f in enumerate(listing)
                    )
                    ws.save_scans(document_id, found)
                    return found

                scans = await asyncio.to_thread(look)
            recap = (await reviewed_recap(state, document_id)).recap if doc else None
            kept = await asyncio.to_thread(ws.dpgf, document_id)
            dpgf = None
            if kept is not None:
                with contextlib.suppress(Exception):  # read when added; a later reader may not
                    lines = await asyncio.to_thread(read_dpgf, kept[1], kept[0]["filename"])
                    dpgf = (kept[0]["filename"], lines)
            cctp = (
                doc.sheet.filename
                if doc
                else (await asyncio.to_thread(ws.original, document_id))[0]
            )
        except DocumentNotFoundError as exc:
            raise HTTPException(404, "not found") from exc
        links = {
            f["path"]: f"/api/v1/documents/{document_id}/folder/{n}" for n, f in enumerate(listing)
        }
        found = summarise(
            listing=listing,
            links=links,
            lot=await asyncio.to_thread(ws.folder_lot, document_id),
            terms=terms,
            asbestos=asbestos,
            scans=scans,
            sheet=doc.sheet if doc else None,
            recap=recap,
            dpgf=dpgf,
            cctp=cctp,
            ocr=settings.ocr_enabled and ocr_engine() is not None,
            pending=pending,
        )
        rules, _ = await asyncio.to_thread(state.company.drop_rules)
        found["drops"] = check_drops(rules, found, datetime.date.today())
        found["drops_assumed"] = rules.assumed
        return found

    @app.get("/api/v1/documents/{document_id}/folder/{n}", tags=["documents"], dependencies=[api])
    async def folder_file(state: StateDep, document_id: str, n: int) -> Response:
        """One file of the tender's folder, as it came."""
        try:
            listing = await asyncio.to_thread(state.workspace.folder_files, document_id)
            data = await asyncio.to_thread(state.workspace.folder_file, document_id, n)
        except DocumentNotFoundError as exc:
            raise HTTPException(404, "not found") from exc
        if data is None or not 0 <= n < len(listing):
            raise HTTPException(404, "no such file in the tender's folder")
        name = PurePosixPath(listing[n]["path"]).name
        return Response(
            data,
            media_type="application/octet-stream",
            headers={"Content-Disposition": f"attachment; filename*=UTF-8''{url_quote(name)}"},
        )

    @app.put("/api/v1/documents/{document_id}/dpgf", tags=["documents"])
    async def add_dpgf(
        state: StateDep, who: Who, document_id: str, file: Annotated[UploadFile, File()]
    ) -> dict[str, Any]:
        """Keep the tender's DPGF (.xlsx): the recap, its workbook and the hand-over sheet use
        it from then on. A second one replaces the first."""
        if not state.workspace.exists(document_id):
            raise HTTPException(404, "document not found")
        data, lines = await read_upload_dpgf(file)
        name = Path(file.filename or "dpgf.xlsx").name
        about = await asyncio.to_thread(
            state.workspace.attach_dpgf, document_id, name, data, by=who.name
        )
        return {**about, "read": len(lines)}

    @app.get("/api/v1/documents/{document_id}/dpgf", tags=["documents"], dependencies=[api])
    async def get_dpgf(state: StateDep, document_id: str) -> Response:
        try:
            kept = await asyncio.to_thread(state.workspace.dpgf, document_id)
        except DocumentNotFoundError as exc:
            raise HTTPException(404, "not found") from exc
        if kept is None:
            raise HTTPException(404, "this tender has no DPGF")
        about, data = kept
        return Response(
            data,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={
                "Content-Disposition": f"attachment; filename*=UTF-8''{url_quote(about['filename'])}"
            },
        )

    @app.delete(
        "/api/v1/documents/{document_id}/dpgf",
        tags=["documents"],
        status_code=204,
        dependencies=[api],
    )
    async def remove_dpgf(state: StateDep, document_id: str) -> Response:
        try:
            found = await asyncio.to_thread(state.workspace.detach_dpgf, document_id)
        except DocumentNotFoundError as exc:
            raise HTTPException(404, "not found") from exc
        if not found:
            raise HTTPException(404, "this tender has no DPGF")
        return Response(status_code=204)

    # ------------------------------------------------------------------ analysis
    class AskBody(BaseModel):
        question: str = Field(min_length=3, max_length=2000)

    @app.post("/api/v1/documents/{document_id}/ask", tags=["analysis"], dependencies=[api, labs])
    async def ask(state: StateDep, document_id: str, body: AskBody) -> Answer:
        doc = await load(state, document_id)
        return await answer_question(
            body.question, doc.index, state.llm, k=settings.retrieval_top_k
        )

    @app.post(
        "/api/v1/documents/{document_id}/check-product", tags=["analysis"], dependencies=[api, labs]
    )
    async def check_product(
        state: StateDep, document_id: str, product: ProductSpec, lang: LangQuery = None
    ) -> list[dict[str, Any]]:
        doc = await load(state, document_id)
        said = lang or settings.lang
        return [
            {**c.model_dump(mode="json"), "reason": reword_note(c.reason, said)}
            for c in compare_product(doc.sheet, product)
        ]

    @app.get(
        "/api/v1/documents/{document_id}/clarifications", tags=["analysis"], dependencies=[api]
    )
    async def clarifications(state: StateDep, document_id: str) -> list[dict[str, Any]]:
        doc = await load(state, document_id)
        return [c.model_dump(mode="json") for c in clarification_questions(doc.sheet, doc.graph)]

    class FeedbackBody(BaseModel):
        field: str
        value: str
        verdict: Literal["correct", "incorrect", "missing"]
        corrected_value: str | None = None
        chunk_id: str | None = None
        comment: str | None = Field(default=None, max_length=2000)

    @app.post("/api/v1/documents/{document_id}/feedback", tags=["analysis"], status_code=201)
    async def feedback(
        state: StateDep, who: Who, document_id: str, body: FeedbackBody
    ) -> dict[str, str]:
        if not state.workspace.exists(document_id):
            raise HTTPException(404, "document not found")
        with state.workspace.sessions.begin() as session:
            session.add(
                FeedbackRow(document_id=document_id, user_name=who.name, **body.model_dump())
            )
        return {"status": "saved"}

    # ------------------------------------------------------------------ jobs
    @app.get("/api/v1/jobs/{job_id}", tags=["jobs"], dependencies=[api])
    async def job(state: StateDep, job_id: str) -> dict[str, Any]:
        found = state.jobs.status(job_id)
        if found is None:
            raise HTTPException(404, "job not found")
        return found

    @app.get("/api/v1/jobs/{job_id}/events", tags=["jobs"], dependencies=[api])
    async def job_events(
        state: StateDep, job_id: str, lang: LangQuery = None
    ) -> EventSourceResponse:
        """The job's progress as it runs, its messages in ``lang``."""
        current = state.jobs.status(job_id)
        if current is None:
            raise HTTPException(404, "job not found")
        queue = state.jobs.subscribe(job_id)
        said = lang or settings.lang

        def told(event: dict[str, Any]) -> str:
            if event.get("message"):
                event = {**event, "message": reword(str(event["message"]), said)}
            return json.dumps(event, default=str)

        async def stream() -> AsyncIterator[dict[str, str]]:
            try:
                snapshot = state.jobs.status(job_id) or current
                yield {"event": "progress", "data": told(snapshot)}
                if snapshot["status"] in ("done", "failed"):
                    return
                while True:
                    event = await queue.get()
                    yield {"event": "progress", "data": told(event)}
                    if event.get("status") in ("done", "failed"):
                        return
            finally:
                state.jobs.unsubscribe(job_id, queue)

        return EventSourceResponse(stream(), ping=15)

    # ------------------------------------------------------------------ agent and tools
    @app.get("/api/v1/tools", tags=["agent"], dependencies=[api, labs])
    async def tools(state: StateDep) -> list[dict[str, Any]]:
        return [
            {"name": t.name, "description": t.description, "input_schema": t.schema()}
            for t in state.tools.tools.values()
        ]

    @app.post("/api/v1/tools/{name}", tags=["agent"], dependencies=[api, labs])
    async def call_tool(state: StateDep, name: str, arguments: dict[str, Any]) -> Any:
        try:
            return await state.tools.call(state.tool_ctx, name, arguments)
        except DocumentNotFoundError as exc:
            raise HTTPException(404, "document not found") from exc
        except ToolError as exc:
            raise HTTPException(400, str(exc)) from exc

    class AgentBody(BaseModel):
        question: str = Field(min_length=3, max_length=4000)
        document_id: str | None = None
        max_steps: int = Field(default=8, ge=1, le=20)

    @app.post("/api/v1/agent", tags=["agent"], dependencies=[api, labs])
    async def run_agent(state: StateDep, body: AgentBody) -> AgentResult:
        if state.llm is None:
            raise HTTPException(409, "the agent needs an LLM: set ZEAL_LLM_MODEL")
        agent = Agent(state.llm, state.tool_ctx, state.tools, max_steps=body.max_steps)
        return await agent.run(body.question, document_id=body.document_id)

    # ------------------------------------------------------------------ UI
    # the interface (built from web/), the previous page at /classic/ for one release,
    # and the print sheet's style
    @app.get("/next", include_in_schema=False)
    @app.get("/next/{rest:path}", include_in_schema=False)
    async def moved(rest: str = "") -> RedirectResponse:
        return RedirectResponse("/", status_code=301)

    @app.get("/handover.css", include_in_schema=False)
    async def handover_style() -> FileResponse:
        return FileResponse(STATIC_DIR / "handover.css", media_type="text/css")

    if (STATIC_DIR / "classic").exists():
        app.mount(
            "/classic", StaticFiles(directory=STATIC_DIR / "classic", html=True), name="classic"
        )
    if (STATIC_DIR / "app").exists():
        app.mount("/", StaticFiles(directory=STATIC_DIR / "app", html=True), name="ui")

    return app


async def _purge_every(workspace: Workspace, days: float) -> None:
    """Delete the documents kept past the retention period: at start, then every hour."""
    while True:
        try:
            removed = await asyncio.to_thread(workspace.purge, days)
        except Exception:
            log.exception("could not delete the documents past the retention period")
        else:
            if removed:
                log.info("deleted %d document(s) added more than %s days ago", len(removed), days)
        await asyncio.sleep(PURGE_EVERY_S)
