"""Command-line interface: ``zeal analyze``, ``ask``, ``agent``, ``serve``, ``mcp``, ``purge``, ``eval``, ``corpus``."""

from __future__ import annotations

import asyncio
import contextlib
import json
from pathlib import Path
from typing import TYPE_CHECKING, Annotated

import typer
from rich.console import Console
from rich.markup import escape
from rich.table import Table

from zeal import __version__
from zeal.config import Settings, get_settings
from zeal.domain.dpgf import DpgfLine
from zeal.domain.spec import FIELD_CATALOG, RequirementStatus, SpecSheet
from zeal.exports import to_csv, to_xlsx
from zeal.i18n import Lang
from zeal.llm.registry import create_embedder, create_llm, text_destinations
from zeal.observability import configure_logging

if TYPE_CHECKING:
    from collections.abc import Iterator

    from zeal.agent.loop import ToolCalls
    from zeal.evaluation.harness import EvalReport, ItemCounts, SizeCounts
    from zeal.pipeline import Analysis, RunPlan
    from zeal.storage.company import CompanySettings
    from zeal.storage.users import Users

app = typer.Typer(
    help="Cited, verified analysis of joinery tender specifications (CCTP).", no_args_is_help=True
)
console = Console()

ModelOpt = Annotated[
    str | None, typer.Option("--model", "-m", help="provider:model, or 'none' for rules only")
]
EmbedOpt = Annotated[
    str | None, typer.Option("--embeddings", "-e", help="provider:model for hybrid search")
]
ToolCallsOpt = Annotated[
    str,
    typer.Option(
        help="How the agent calls tools: auto (native where the server takes it), native or json"
    ),
]
DataDirOpt = Annotated[
    Path | None, typer.Option("--data-dir", help="The server's data folder (ZEAL_DATA_DIR).")
]


def _tool_calls(value: str) -> ToolCalls:
    from zeal.agent.loop import TOOL_CALLS  # noqa: PLC0415

    if value not in TOOL_CALLS:
        raise typer.BadParameter(f"one of {', '.join(TOOL_CALLS)}", param_hint="--tool-calls")
    return value


def _settings(model: str | None, embeddings: str | None) -> Settings:
    base = get_settings()
    update: dict[str, object] = {}
    if model is not None:
        update["llm_model"] = model
    if embeddings is not None:
        update["embedding_model"] = embeddings
    settings = base.model_copy(update=update)
    configure_logging(settings.log_level, json_output=settings.log_json)
    return settings


def _print_sheet(sheet: SpecSheet) -> None:
    table = Table(title=f"{sheet.filename} · {sheet.model}", show_lines=False)
    for col in ("Field", "Value", "Scope", "Where", "Status"):
        table.add_column(col, overflow="fold")
    colors = {
        RequirementStatus.VERIFIED: "green",
        RequirementStatus.UNVERIFIED: "yellow",
        RequirementStatus.INVALID: "red",
    }
    for req in sheet.requirements:
        table.add_row(
            FIELD_CATALOG[req.field].label,
            req.value,
            req.scope or "",
            req.citation.locator if req.citation else "",
            f"[{colors[req.status]}]{req.status.value}[/] {req.confidence:.0%}",
        )
    console.print(table)
    usage = sheet.usage
    cost = f"${usage.cost_usd:.4f}" if usage.cost_usd is not None else "n/a"
    console.print(
        f"{len(sheet.requirements)} requirements · coverage {sheet.coverage():.0%} · "
        f"{usage.calls} LLM calls · {usage.input_tokens + usage.output_tokens} tokens · cost {cost} · "
        f"{usage.seconds:.1f}s"
    )
    if sheet.summary:
        console.print(f"\n[bold]Brief[/]\n{sheet.summary}")
    for warning in sheet.warnings:
        console.print(f"[yellow]warning:[/] {warning}")


@app.command()
def analyze(
    file: Annotated[
        Path, typer.Argument(exists=True, dir_okay=False, help="CCTP as PDF, DOCX, TXT or MD")
    ],
    *,
    model: ModelOpt = None,
    embeddings: EmbedOpt = None,
    output: Annotated[
        Path | None, typer.Option("--output", "-o", help="Write .json, .csv or .xlsx")
    ] = None,
    save: Annotated[bool, typer.Option(help="Store in the workspace for ask/agent/serve")] = True,
    recap: Annotated[
        Path | None,
        typer.Option("--recap", help="Also write the drafted technical recap (.xlsx)"),
    ] = None,
    dpgf: Annotated[
        Path | None,
        typer.Option(
            "--dpgf",
            exists=True,
            dir_okay=False,
            help="The tender's DPGF (.xlsx): the recap lists each item's priced lines",
        ),
    ] = None,
    lang: Annotated[
        Lang | None,
        typer.Option("--lang", help="Language of the recap: fr or en (default: ZEAL_LANG, fr)"),
    ] = None,
    estimate: Annotated[
        bool,
        typer.Option(
            "--estimate",
            help="Count the model's calls, tokens and cost for this CCTP, then stop: "
            "nothing is sent and nothing is written",
        ),
    ] = False,
) -> None:
    """Analyse a CCTP and print its spec sheet."""
    settings = _settings(model, embeddings)
    if estimate:
        _estimate(file, settings)
        return
    # Check where results go before the analysis runs, not after it.
    if output:
        _check_target(output, (".json", ".csv", ".xlsx"), "--output")
    if recap:
        from zeal.handover import load_forms  # noqa: PLC0415
        from zeal.recap import load_templates  # noqa: PLC0415

        _check_target(recap, (".xlsx",), "--recap")
        where = settings.recap_template
        templates = load_templates(where) if where else []
        forms = load_forms(where) if where else []
    lines = _read_dpgf(dpgf, recap=recap) if dpgf else None
    _say_where_text_goes(settings)

    async def run() -> Analysis:
        from zeal.pipeline import analyze as run_pipeline  # noqa: PLC0415

        llm = create_llm(settings.llm_model, settings)
        embedder = create_embedder(settings.embedding_model, settings)
        try:
            with console.status("Analysing...") as status:

                async def progress(stage: str, fraction: float, message: str) -> None:
                    if stage == "llm":  # the model's calls and cost, before it runs
                        console.print(message)
                    status.update(f"[{fraction:.0%}] {message}")

                analysis = await run_pipeline(
                    file.read_bytes(),
                    file.name,
                    settings=settings,
                    llm=llm,
                    embedder=embedder,
                    progress=progress,
                )
            if save:
                from zeal.storage.workspace import Workspace  # noqa: PLC0415

                workspace = Workspace(settings)
                workspace.register(
                    analysis.document_id, file.name, analysis.document.media_type, file.read_bytes()
                )
                workspace.save(analysis)
                console.print(f"Saved as document [bold]{analysis.document_id}[/]")
            return analysis
        finally:
            if llm:
                await llm.aclose()
            if embedder:
                await embedder.aclose()

    analysis = asyncio.run(run())
    sheet = analysis.sheet
    _print_sheet(sheet)
    if recap:
        from zeal.extraction.confidence import rules_to_check  # noqa: PLC0415
        from zeal.recap import recap_workbook  # noqa: PLC0415

        check = rules_to_check(settings.recap_check_below)
        said = lang or settings.lang
        recap.write_bytes(
            recap_workbook(sheet, analysis.chunks, templates, lines, check, lang=said, forms=forms)
        )
        console.print(f"Wrote {recap}")
    if output:
        _write_sheet(output, sheet)


def _write_sheet(path: Path, sheet: SpecSheet) -> None:
    suffix = path.suffix.lower()
    if suffix == ".json":
        path.write_text(sheet.model_dump_json(indent=2))
    elif suffix == ".csv":
        path.write_text(to_csv(sheet), encoding="utf-8-sig")
    else:
        path.write_bytes(to_xlsx(sheet))
    console.print(f"Wrote {path}")


def _estimate(file: Path, settings: Settings) -> None:
    from zeal.pipeline import estimate  # noqa: PLC0415

    llm = create_llm(settings.llm_model, settings)
    if llm is None:
        console.print("No model is set: the rules read the CCTP, at no charge.")
        return

    data = file.read_bytes()

    async def run() -> RunPlan:
        try:
            return await estimate(data, file.name, settings=settings, llm=llm)
        finally:
            await llm.aclose()

    plan = asyncio.run(run())
    console.print(f"{plan.model}: {plan.describe()}.")
    if refused := plan.over(settings.llm_max_cost_usd):
        console.print(f"[yellow]{refused}[/]")


def _read_dpgf(path: Path, *, recap: Path | None) -> list[DpgfLine]:
    from zeal.ingest.dpgf import read_dpgf  # noqa: PLC0415

    if not recap:
        raise typer.BadParameter("the DPGF goes into the recap: add --recap", param_hint="--dpgf")
    try:
        lines = read_dpgf(path.read_bytes(), path.name)
    except ValueError as error:
        raise typer.BadParameter(str(error), param_hint="--dpgf") from error
    console.print(f"Read {len(lines)} priced lines from {path.name}")
    return lines


def _say_where_text_goes(settings: Settings) -> None:
    """Say before a run that the tender text leaves this computer's network, and where to."""
    hosts = text_destinations(settings)
    if hosts:
        console.print(
            f"[yellow]The tender text is sent to {', '.join(hosts)}, "
            "outside this computer's network.[/]"
        )


def _check_target(path: Path, suffixes: tuple[str, ...], option: str) -> None:
    if path.suffix.lower() not in suffixes:
        raise typer.BadParameter(f"must end with {' or '.join(suffixes)}", param_hint=option)
    if not path.parent.is_dir():
        raise typer.BadParameter(f"folder {path.parent} does not exist", param_hint=option)


@app.command()
def ask(
    document_id: Annotated[str, typer.Argument(help="Id printed by 'zeal analyze'")],
    question: Annotated[str, typer.Argument()],
    model: ModelOpt = None,
) -> None:
    """Ask a question about an analysed CCTP and get a cited answer."""
    settings = _settings(model, None)
    _say_where_text_goes(settings)

    async def run() -> None:
        from zeal.qa import answer_question  # noqa: PLC0415
        from zeal.storage.workspace import Workspace  # noqa: PLC0415

        llm = create_llm(settings.llm_model, settings)
        workspace = Workspace(
            settings, embedder=create_embedder(settings.embedding_model, settings)
        )
        doc = await workspace.load(document_id)
        answer = await answer_question(question, doc.index, llm, k=settings.retrieval_top_k)
        console.print(answer.answer)
        for cite in answer.citations:
            mark = "✓" if cite.match_score >= 0.88 else "?"
            console.print(f"  {mark} [{cite.chunk_id}] {cite.locator}: “{cite.quote[:160]}”")
        if llm:
            await llm.aclose()

    asyncio.run(run())


@app.command()
def agent(
    question: Annotated[str, typer.Argument()],
    *,
    document_id: Annotated[str | None, typer.Option("--doc", "-d")] = None,
    model: ModelOpt = None,
    max_steps: int = 8,
    tool_calls: ToolCallsOpt = "auto",
    trace: Annotated[bool, typer.Option(help="Print every tool call")] = False,
) -> None:
    """Let the agent answer using the tools (search, requirements, graph, product checks)."""
    settings = _settings(model, None)
    _say_where_text_goes(settings)
    mode = _tool_calls(tool_calls)

    async def run() -> None:
        from zeal.agent.loop import Agent  # noqa: PLC0415
        from zeal.agent.tools import ToolContext  # noqa: PLC0415
        from zeal.storage.workspace import Workspace  # noqa: PLC0415

        llm = create_llm(settings.llm_model, settings)
        if llm is None:
            raise typer.BadParameter("the agent needs a model: --model ollama:qwen3:8b")
        workspace = Workspace(settings)

        async def list_docs() -> list[dict[str, object]]:
            return workspace.list_documents()

        agent = Agent(
            llm,
            ToolContext(workspace.load, list_docs),
            max_steps=max_steps,
            tool_calls=mode,
        )
        result = await agent.run(question, document_id=document_id)
        if trace:
            for i, step in enumerate(result.steps, 1):
                console.print(
                    f"[dim]{i}. {step.action} {json.dumps(step.arguments, ensure_ascii=False)}[/]"
                )
        console.print(result.answer)
        await llm.aclose()

    asyncio.run(run())


@app.command()
def serve(
    host: str = "127.0.0.1",
    port: int = 8000,
    model: ModelOpt = None,
    embeddings: EmbedOpt = None,
) -> None:
    """Run the API and web UI."""
    import uvicorn  # noqa: PLC0415

    from zeal.api.app import create_app  # noqa: PLC0415

    settings = _settings(model, embeddings)
    _say_where_text_goes(settings)
    uvicorn.run(create_app(settings), host=host, port=port)


@app.command()
def mcp(model: ModelOpt = None) -> None:
    """Run the MCP server over stdio (for Claude Desktop, IDEs and other agents)."""
    from zeal.mcp_server import run  # noqa: PLC0415

    settings = _settings(model, None)
    if not settings.labs:
        console.print("[red]The MCP server is in Labs: set ZEAL_LABS=true to run it.[/red]")
        raise typer.Exit(1)
    run(settings)


@app.command()
def purge(
    older_than: Annotated[
        float,
        typer.Option(
            "--older-than", min=0, help="Delete the documents added more than this many days ago."
        ),
    ],
    data_dir: Annotated[
        Path | None, typer.Option("--data-dir", help="The server's data folder (ZEAL_DATA_DIR).")
    ] = None,
    dry_run: Annotated[bool, typer.Option("--dry-run", help="List them, delete nothing.")] = False,
) -> None:
    """Delete stored documents past an age, with their files, analysis and review."""
    from zeal.storage.workspace import Workspace  # noqa: PLC0415

    settings = _settings(None, None)
    if data_dir is not None:
        settings = settings.model_copy(update={"data_dir": data_dir})
    workspace = Workspace(settings)
    try:
        names = {d["id"]: d["title"] or d["filename"] for d in workspace.list_documents()}
        due = workspace.purge(older_than, dry_run=dry_run)
    finally:
        workspace.close()
    for document_id in due:
        console.print(f"{document_id}  {names.get(document_id, '')}")
    verb = "to delete" if dry_run else "deleted"
    console.print(f"{len(due)} document(s) {verb}; any being analysed is kept.")


users = typer.Typer(
    help="People who may use the server, each with a key of their own.", no_args_is_help=True
)
app.add_typer(users, name="users")


@contextlib.contextmanager
def _users_of(data_dir: Path | None) -> Iterator[Users]:
    from zeal.storage.users import Users  # noqa: PLC0415
    from zeal.storage.workspace import Workspace  # noqa: PLC0415

    settings = _settings(None, None)
    if data_dir is not None:
        settings = settings.model_copy(update={"data_dir": data_dir})
    workspace = Workspace(settings)
    try:
        yield Users(workspace.sessions)
    finally:
        workspace.close()


def _give_key(name: str, key: str) -> None:
    console.print(f"The key of {name}, shown this once; they send it as X-API-Key:", style="bold")
    typer.echo(key)


@users.command("add")
def users_add(
    name: Annotated[str, typer.Argument(help="Their name, shown on what they add and change.")],
    admin: Annotated[bool, typer.Option("--admin", help="May also delete documents.")] = False,
    data_dir: DataDirOpt = None,
) -> None:
    """Add a person and print their key. From then on, every request needs a key."""
    from zeal.storage.users import UserError  # noqa: PLC0415

    with _users_of(data_dir) as people:
        try:
            key = people.add(name, "admin" if admin else "member")
        except UserError as exc:
            raise typer.BadParameter(str(exc), param_hint="NAME") from exc
    _give_key(name.strip(), key)


@users.command("key")
def users_key(
    name: Annotated[str, typer.Argument(help="The user's name.")],
    data_dir: DataDirOpt = None,
) -> None:
    """Give a user a new key: the old one and its sessions stop, a revoked user is back."""
    from zeal.storage.users import UserError  # noqa: PLC0415

    with _users_of(data_dir) as people:
        try:
            key = people.new_key(name)
        except UserError as exc:
            raise typer.BadParameter(str(exc), param_hint="NAME") from exc
    _give_key(name.strip(), key)


@users.command("revoke")
def users_revoke(
    name: Annotated[str, typer.Argument(help="The user's name.")],
    data_dir: DataDirOpt = None,
) -> None:
    """Stop a user's key and sessions now; their name stays on what they did."""
    from zeal.storage.users import UserError  # noqa: PLC0415

    with _users_of(data_dir) as people:
        try:
            people.revoke(name)
        except UserError as exc:
            raise typer.BadParameter(str(exc), param_hint="NAME") from exc
    console.print(f"{name.strip()} can no longer sign in.")


@users.command("list")
def users_list(data_dir: DataDirOpt = None) -> None:
    """The users, their role, and when they were added or revoked."""
    with _users_of(data_dir) as people:
        rows = people.listing()
    table = Table("Name", "Role", "Added", "Revoked")
    for row in rows:
        revoked = row["revoked_at"]
        table.add_row(
            row["name"],
            row["role"],
            f"{row['created_at']:%Y-%m-%d}",
            f"{revoked:%Y-%m-%d}" if revoked else "",
        )
    console.print(table if rows else "No users: the server's own key, if any, signs in.")


rules = typer.Typer(
    help="The company's drop rules, checked on every tender's summary. Kept in the server's "
    "database, never in the code.",
    no_args_is_help=True,
)
app.add_typer(rules, name="rules")


@contextlib.contextmanager
def _company_of(data_dir: Path | None) -> Iterator[CompanySettings]:
    from zeal.storage.company import CompanySettings  # noqa: PLC0415
    from zeal.storage.workspace import Workspace  # noqa: PLC0415

    settings = _settings(None, None)
    if data_dir is not None:
        settings = settings.model_copy(update={"data_dir": data_dir})
    workspace = Workspace(settings)
    try:
        yield CompanySettings(workspace.sessions)
    finally:
        workspace.close()


@rules.command("set")
def rules_set(
    path: Annotated[
        Path,
        typer.Argument(exists=True, dir_okay=False, help="TOML or JSON file: a list of [[rules]]."),
    ],
    data_dir: DataDirOpt = None,
) -> None:
    """Replace the drop rules with those of a file; the earlier ones stay in the history."""
    import tomllib  # noqa: PLC0415

    from pydantic import ValidationError  # noqa: PLC0415

    from zeal.drops import DropRules  # noqa: PLC0415

    try:
        text = path.read_text(encoding="utf-8")
        raw = json.loads(text) if path.suffix.lower() == ".json" else tomllib.loads(text)
        found = DropRules.model_validate(raw)
    except (ValueError, ValidationError) as exc:  # tomllib's and json's errors are ValueErrors
        raise typer.BadParameter(str(exc), param_hint="PATH") from exc
    with _company_of(data_dir) as company:
        version = company.set_drop_rules(found, "console")
    console.print(f"{len(found.rules)} drop rule(s) saved as version {version['version']}.")


@rules.command("show")
def rules_show(data_dir: DataDirOpt = None) -> None:
    """The drop rules in force, as JSON."""
    with _company_of(data_dir) as company:
        found, version = company.drop_rules()
    if version is None:
        console.print("No drop rules: `zeal rules set FILE` sets them.")
        return
    typer.echo(json.dumps({**found.model_dump(mode="json"), "version": version}, indent=2))


@rules.command("history")
def rules_history(data_dir: DataDirOpt = None) -> None:
    """Every version of the drop rules: who saved it, when, how many rules."""
    with _company_of(data_dir) as company:
        rows = company.history()
    table = Table("Version", "Saved by", "At", "Rules")
    for row in rows:
        table.add_row(
            str(row["version"]), row["by"] or "", row["at"][:16], str(len(row["value"]["rules"]))
        )
    console.print(table if rows else "No drop rules yet.")


def _load_report(path: Path, hint: str) -> EvalReport:
    from zeal.evaluation.harness import EvalReport  # noqa: PLC0415

    try:
        return EvalReport.model_validate_json(path.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise typer.BadParameter("not an eval report (zeal eval --json)", param_hint=hint) from exc


@app.command()
def compare(
    base: Annotated[
        Path, typer.Argument(exists=True, dir_okay=False, help="Reference run (eval --json).")
    ],
    new: Annotated[
        Path, typer.Argument(exists=True, dir_okay=False, help="Run to compare (eval --json).")
    ],
) -> None:
    """Paired difference between two eval reports on the same cases and keys."""
    from zeal.evaluation.compare import compare as compare_reports  # noqa: PLC0415

    try:
        result = compare_reports(_load_report(base, "BASE"), _load_report(new, "NEW"))
    except ValueError as exc:  # different keys or cases
        raise typer.BadParameter(str(exc), param_hint="NEW") from exc
    console.print(f"{result.cases} cases")
    for label, score in (("strict F1", result.strict), ("lenient F1", result.lenient)):
        console.print(
            f"{label} {score.base:.3f} -> {score.new:.3f}: {score.delta:+.3f} "
            f"(95% {score.ci[0]:+.3f} to {score.ci[1]:+.3f}), up {score.up}, down {score.down}"
        )
    console.print(
        f"strict precision {result.strict_precision_delta:+.3f}, "
        f"recall {result.strict_recall_delta:+.3f}"
    )


def _write_rule_table(path: Path, report: EvalReport) -> None:
    from zeal.extraction.confidence import RuleRecord, rule_print, rule_table  # noqa: PLC0415
    from zeal.extraction.rules import RULES  # noqa: PLC0415

    m = report.manifest
    prints = {rule.name: rule_print(rule) for rule in RULES}
    records = {
        name: RuleRecord(predicted=c.predicted, correct=c.correct, pattern=prints.get(name))
        for name, c in report.rules.items()
    }
    table = rule_table(
        records,
        scorer_version=m.scorer_version if m else None,
        git_commit=m.git_commit if m else None,
        keys_sha256=m.keys_sha256 if m else None,
        cases=len(report.cases),
    )
    path.write_text(json.dumps(table, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    console.print(f"Wrote the rule record to {path}")


def _print_items(it: ItemCounts) -> None:
    from zeal.evaluation.items import EXTRA_CAUSES, MISS_CAUSES  # noqa: PLC0415

    console.print(
        f"items            {it.found} of {it.expected} found, {it.predicted} in the recap · "
        f"values on their own item: {it.coverage:.0%} of the key's, "
        f"{it.pasteable:.0%} of those shown"
    )
    for title, causes, labels in (
        ("key values missed", it.missed, MISS_CAUSES),
        ("values shown extra", it.extra, EXTRA_CAUSES),
    ):
        if causes:
            ranked = sorted(causes.items(), key=lambda kv: -kv[1])
            console.print(f"  {title}: " + " · ".join(f"{n} {labels[c]}" for c, n in ranked))
    fields = sorted(
        set(it.shown_by_field) | set(it.expected_by_field),
        key=lambda f: (
            -(it.shown_by_field.get(f, 0) - it.found_by_field.get(f, 0)),
            -it.expected_by_field.get(f, 0),
            f,
        ),
    )
    if fields:
        by_field = Table(title="Item values by field, most wrong first")
        for col in ("Field", "Shown", "Right on their item", "In the key"):
            by_field.add_column(col)
        for f in fields:
            shown, right = it.shown_by_field.get(f, 0), it.found_by_field.get(f, 0)
            by_field.add_row(f, str(shown), str(right), str(it.expected_by_field.get(f, 0)))
        console.print(by_field)
    if it.missed_by_field:
        _print_missed_by_field(it)
    if it.values_to_check or it.lines_to_check:
        console.print(
            f"  to check: {it.lines_to_check} lines offered apart, a shared clause once · "
            f"{it.values_to_check} values on the items found, "
            f"{it.found_to_check} of them right on their own item"
        )


def _print_missed_by_field(it: ItemCounts) -> None:
    """Why the key values of each field are missing from their items, most missed first."""
    from zeal.evaluation.items import MISS_CAUSES  # noqa: PLC0415

    missed: dict[str, dict[str, int]] = {}
    for key, n in it.missed_by_field.items():
        field, cause = key.rsplit(" ", 1)
        missed.setdefault(field, {})[cause] = n
    table = Table(title="Key values missed on their item, by field and cause")
    for col in ("Field", "Missed", *MISS_CAUSES.values()):
        table.add_column(col)
    for field, causes in sorted(missed.items(), key=lambda kv: (-sum(kv[1].values()), kv[0])):
        counts = [str(causes.get(cause, 0)) for cause in MISS_CAUSES]
        table.add_row(field, str(sum(causes.values())), *counts)
    console.print(table)


def _print_book(report: EvalReport) -> None:
    """The item book's counts: against the item keys, and its sizes against the DPGFs."""
    if report.items is not None:
        _print_items(report.items)
    if report.sizes is not None:
        _print_sizes(report.sizes)


def _print_sizes(sz: SizeCounts) -> None:
    unread = f" · {sz.unread} DPGF unreadable" if sz.unread else ""
    console.print(
        f"sizes            {sz.sized} of {sz.items} items sized from the CCTP, "
        f"{sz.priced} from the DPGF, {sz.both} from both · "
        f"{sz.agreed} of {sz.checked} CCTP sizes on those given by the DPGF too "
        f"({sz.agreement:.0%}){unread}"
    )


@app.command("eval")
def evaluate(
    golden_dir: Annotated[Path, typer.Argument(file_okay=False)] = Path("evals/golden"),
    *,
    model: ModelOpt = None,
    min_f1: Annotated[float, typer.Option(help="Fail (exit 1) below this strict micro F1")] = 0.0,
    blind: Annotated[
        bool,
        typer.Option(help="Counts only: hide case names and missed values (held-out sets)."),
    ] = False,
    json_out: Annotated[
        Path | None, typer.Option("--json", help="Also write the full report as JSON.")
    ] = None,
    save_predictions: Annotated[
        Path | None,
        typer.Option(help="Write each case's spec sheet to this folder, to score it again."),
    ] = None,
    predictions: Annotated[
        Path | None,
        typer.Option(
            exists=True, file_okay=False, help="Score saved spec sheets: no model is run."
        ),
    ] = None,
    rules: Annotated[
        bool, typer.Option("--rules/--no-rules", help="Run the rules (off: the model alone).")
    ] = True,
    resume: Annotated[
        bool,
        typer.Option(
            help="Keep the sheets already in --save-predictions whose model calls all "
            "succeeded; run only the other cases."
        ),
    ] = False,
    rule_table: Annotated[
        Path | None,
        typer.Option(
            "--rule-table",
            dir_okay=False,
            help="Write each rule's strict counts, the record the recap judges rules by "
            "(src/zeal/extraction/rule_record.json). Train sets only.",
        ),
    ] = None,
) -> None:
    """Score extraction against the golden set (per-field precision, recall, F1)."""
    from zeal.corpus.split import SEAL_FILE  # noqa: PLC0415
    from zeal.evaluation.harness import run_eval  # noqa: PLC0415

    sealed = (golden_dir / SEAL_FILE).exists()
    if sealed and save_predictions is not None:
        # Saved sheets hold the values; a sealed set only ever gives counts.
        raise typer.BadParameter(
            "a sealed set never saves its values", param_hint="--save-predictions"
        )
    if resume and save_predictions is None:
        raise typer.BadParameter("resumes the folder of --save-predictions", param_hint="--resume")
    if rule_table is not None and (blind or sealed or not rules):
        # Rules are judged on the train tenders only, so held-out scores stay blind to them.
        raise typer.BadParameter(
            "rules are judged with the rules on, on a train set: not --blind, sealed or --no-rules",
            param_hint="--rule-table",
        )
    settings = _settings(model, None).model_copy(update={"rules_enabled": rules})
    report = asyncio.run(
        run_eval(
            golden_dir,
            settings,
            save_to=save_predictions,
            predictions=predictions,
            resume=resume,
        )
    )
    if sealed:
        # A sealed test set only ever reports counts, and every look is logged:
        # the number of looks is part of the result.
        with (golden_dir / SEAL_FILE).open("a", encoding="utf-8") as log:
            log.write(
                f"{report.manifest.model_dump_json() if report.manifest else '{}'}"
                f" strict_f1={report.strict_f1:.4f}\n"
            )
    if rule_table is not None:
        _write_rule_table(rule_table, report)
    if blind or sealed:
        report = report.blinded()
    if json_out is not None:
        json_out.write_text(report.model_dump_json(indent=2), encoding="utf-8")
    table = Table(title=f"Evaluation · {report.model}")
    for col in ("Case", "Precision", "Recall", "F1", "Strict F1", "Grounded", "Cost"):
        table.add_column(col)
    for case in report.cases:
        cost = f"${case.cost_usd:.4f}" if case.cost_usd is not None else "n/a"
        table.add_row(
            case.name,
            f"{case.precision:.2f}",
            f"{case.recall:.2f}",
            f"{case.f1:.2f}",
            f"{case.strict_f1:.2f}",
            f"{case.grounded_rate:.0%}",
            cost,
        )
    console.print(table)
    if report.manifest is not None:
        m = report.manifest
        console.print(
            f"scorer v{m.scorer_version} · code {m.git_commit or 'unknown'} · "
            f"keys {m.keys_sha256} ({m.cases} cases) · {m.model}"
            + ("" if m.rules else " · rules off")
            + (f" · item keys {m.item_keys_sha256}" if m.item_keys_sha256 else "")
        )
    for label, p, r, f, (lo, hi) in (
        ("lenient", report.precision, report.recall, report.f1, report.f1_ci),
        (
            "strict",
            report.strict_precision,
            report.strict_recall,
            report.strict_f1,
            report.strict_f1_ci,
        ),
    ):
        console.print(
            f"micro F1 {label:<7} {f:.3f} (95% CI {lo:.3f}-{hi:.3f}) · P {p:.3f} · R {r:.3f}"
        )
    console.print(
        f"overlap F1       {report.overlap_f1:.3f} (words shared with the key) · "
        f"P {report.overlap_precision:.3f} · R {report.overlap_recall:.3f}"
    )
    _print_book(report)
    failed = [c.failed_groups for c in report.cases if c.failed_groups]
    if failed:
        console.print(
            f"[yellow]{sum(failed)} model calls failed in {len(failed)} cases: their fields "
            "are missing. Run again with --resume to retry them.[/]"
        )
    fields = Table(title="Strict errors by field")
    for col in ("Field", "Expected", "Missed", "Predicted", "Extra"):
        fields.add_column(col)
    for name, c in report.fields.items():
        if c.misses or c.extras:
            fields.add_row(name, str(c.expected), str(c.misses), str(c.predicted), str(c.extras))
    console.print(fields)
    noisy = [(name, rc) for name, rc in report.rules.items() if rc.extras][:15]
    if noisy:
        by_rule = Table(title="Rules with the most extras (strict)")
        for col in ("Rule", "Predicted", "Correct", "Extra", "Precision"):
            by_rule.add_column(col)
        for name, rc in noisy:
            by_rule.add_row(
                name,
                str(rc.predicted),
                str(rc.correct),
                str(rc.extras),
                f"{rc.correct / rc.predicted:.2f}",
            )
        console.print(by_rule)
    for miss in report.misses[:30]:
        console.print(f"  [yellow]missed[/] {miss}")
    if report.strict_f1 < min_f1:
        raise typer.Exit(1)


def _check_question_keys(folder: Path, settings: Settings, *, blind: bool) -> None:
    from zeal.evaluation.questions import check_questions  # noqa: PLC0415

    checked, problems = asyncio.run(check_questions(folder, settings))
    errors = sum(p.error for p in problems)
    for p in problems if not blind else []:
        mark = "[red]error[/]" if p.error else "[yellow]warning[/]"
        console.print(f"  {mark} {p.case} {p.id}: {p.problem}: {p.detail}")
    console.print(
        f"{checked} questions checked · {errors} errors · {len(problems) - errors} warnings"
    )
    if errors:
        raise typer.Exit(1)


@app.command("eval-questions")
def evaluate_questions(
    folder: Annotated[Path, typer.Argument(file_okay=False)] = Path("evals/golden"),
    *,
    model: ModelOpt = None,
    embeddings: EmbedOpt = None,
    answerer: Annotated[
        str, typer.Option(help="agent (tools, several steps) or qa (one search, one call)")
    ] = "agent",
    max_steps: Annotated[int, typer.Option(help="Agent steps a question at most")] = 8,
    tool_calls: ToolCallsOpt = "auto",
    blind: Annotated[
        bool, typer.Option(help="Counts only: hide case names, questions and answers.")
    ] = False,
    json_out: Annotated[
        Path | None, typer.Option("--json", help="Also write the full report as JSON.")
    ] = None,
    check: Annotated[
        bool,
        typer.Option(help="Only check the keys, without a model: evidence quotes in the tender."),
    ] = False,
) -> None:
    """Score answers to estimator questions: right, and citing the passage that says it."""
    from zeal.corpus.split import SEAL_FILE  # noqa: PLC0415
    from zeal.evaluation.questions import ANSWERERS, run_questions  # noqa: PLC0415

    if answerer not in ANSWERERS:
        raise typer.BadParameter(f"one of {', '.join(ANSWERERS)}", param_hint="--answerer")
    mode = _tool_calls(tool_calls)
    settings = _settings(model, embeddings)
    if check:
        _check_question_keys(folder, settings, blind=blind or (folder / SEAL_FILE).exists())
        return
    try:
        report = asyncio.run(
            run_questions(
                folder,
                settings,
                answerer=answerer,
                max_steps=max_steps,
                tool_calls=mode,
            )
        )
    except ValueError as error:
        raise typer.BadParameter(str(error)) from error
    sealed = (folder / SEAL_FILE).exists()
    if sealed:
        # As for extraction: a sealed set reports counts only, and every look is logged.
        with (folder / SEAL_FILE).open("a", encoding="utf-8") as log:
            log.write(
                f"{report.manifest.model_dump_json()} questions_passed={report.pass_rate:.4f}\n"
            )
    if blind or sealed:
        report = report.blinded()
    if json_out is not None:
        json_out.write_text(report.model_dump_json(indent=2), encoding="utf-8")
    m = report.manifest
    how = f" ({m.tool_calls} tool calls)" if m.tool_calls else ""
    table = Table(title=f"Questions · {m.answerer}{how} · {m.model}")
    for col in ("Kind", "Questions", "Right", "Passed"):
        table.add_column(col)
    for kind, counts in report.kinds.items():
        table.add_row(kind, str(counts.total), str(counts.right), str(counts.passed))
    console.print(table)
    console.print(
        f"scorer v{m.scorer_version} · code {m.git_commit or 'unknown'} · "
        f"questions {m.questions_sha256} ({m.questions} in {m.cases} cases)"
    )
    lo, hi = report.pass_ci
    console.print(
        f"passed {report.passed}/{report.total} ({report.pass_rate:.0%}, 95% CI "
        f"{lo:.0%}-{hi:.0%}) · right {report.right}/{report.total} · "
        f"{report.tool_calls:.1f} tool calls and {report.seconds:.1f} s a question"
    )
    for r in report.results:
        if not r.passed:
            detail = f" {r.detail}" if r.detail else ""
            console.print(f"  [yellow]{r.case} {r.id}[/] {r.reason}{detail}  {r.question}")


corpus = typer.Typer(help="Grow the evaluation corpus from public tenders.", no_args_is_help=True)
app.add_typer(corpus, name="corpus")


@corpus.command("find")
def corpus_find(
    out: Annotated[Path, typer.Option("--out", "-o", help="CSV to write")] = Path("leads.csv"),
    days: Annotated[int, typer.Option(help="Notices published in the last N days")] = 60,
    dept: Annotated[
        list[str] | None, typer.Option("--dept", help="Department code, repeatable")
    ] = None,
    include_closed: Annotated[
        bool, typer.Option(help="Also list notices whose deadline has passed")
    ] = False,
    max_records: Annotated[int, typer.Option(help="Notices to scan at most")] = 500,
) -> None:
    """List BOAMP notices with a joinery lot and the link to download the DCE."""
    import httpx  # noqa: PLC0415

    from zeal.corpus.boamp import search, to_csv  # noqa: PLC0415

    with httpx.Client(timeout=30, headers={"User-Agent": "zeal-corpus"}) as client:
        leads = list(
            search(
                client,
                days=days,
                open_only=not include_closed,
                departments=dept or (),
                max_records=max_records,
            )
        )
    out.write_text(to_csv(leads), encoding="utf-8")
    table = Table(title=f"{len(leads)} notices with a joinery lot")
    for col in ("Published", "Deadline", "Dept", "Buyer", "Joinery lot"):
        table.add_column(col, overflow="fold")
    for lead in leads[:20]:
        lot = lead.joinery_lots[0]
        table.add_row(
            lead.published,
            lead.deadline[:10],
            " ".join(lead.departments),
            lead.buyer[:40],
            lot.label[:60],
        )
    console.print(table)
    console.print(f"Saved to {out}. Download each DCE from its link; nothing is fetched here.")


def _data_settings(data_dir: Path | None) -> Settings:
    settings = _settings(None, None)
    return settings if data_dir is None else settings.model_copy(update={"data_dir": data_dir})


@app.command()
def backup(
    folder: Annotated[
        Path,
        typer.Argument(file_okay=False, help="Where to write the backup; best on another disk."),
    ],
    keep: Annotated[
        int | None,
        typer.Option("--keep", min=1, help="Then remove the backups in FOLDER past this many."),
    ] = None,
    data_dir: DataDirOpt = None,
) -> None:
    """Copy the database and every document's files into one zip, even while the server runs."""
    from zeal.storage import backup as backups  # noqa: PLC0415

    try:
        result = backups.backup(_data_settings(data_dir), folder, keep=keep)
    except backups.BackupError as exc:
        console.print(f"[red]{escape(str(exc))}[/]")
        raise typer.Exit(1) from exc
    size = result.size_bytes
    shown = f"{size / 1e6:.1f} MB" if size >= 100_000 else f"{size / 1e3:.0f} kB"
    console.print(
        f"{result.documents} document(s), {result.files} file(s): {escape(str(result.path))} "
        f"({shown})"
    )
    for path in result.removed:
        console.print(f"Removed {escape(path.name)}")


@app.command()
def restore(
    archive: Annotated[Path, typer.Argument(exists=True, dir_okay=False, help="A backup zip.")],
    data_dir: DataDirOpt = None,
    check: Annotated[
        bool, typer.Option("--check", help="Check every file of the backup, restore nothing.")
    ] = False,
) -> None:
    """Restore a backup into an empty data folder. Stop the server first."""
    from zeal.storage import backup as backups  # noqa: PLC0415

    try:
        manifest = backups.restore(archive, _data_settings(data_dir), check_only=check)
    except backups.BackupError as exc:
        console.print(f"[red]{escape(str(exc))}[/]")
        raise typer.Exit(1) from exc
    done = "checked, every file matches" if check else "restored"
    console.print(
        f"{manifest.documents} document(s), {len(manifest.files) - 1} file(s) {done}. "
        f"Backup made {manifest.created_at:%Y-%m-%d %H:%M} UTC by zeal {manifest.zeal}."
    )


@app.command()
def version() -> None:
    """Print the version."""
    console.print(__version__)


@corpus.command("split")
def corpus_split(
    manifest: Annotated[Path, typer.Argument(exists=True, dir_okay=False)],
    out: Annotated[Path, typer.Option("--out", "-o", help="Split file (JSON)")] = Path(
        "splits.json"
    ),
    salt: Annotated[
        str | None, typer.Option(help="Seed of the draw; kept from --out when it exists")
    ] = None,
) -> None:
    """Assign downloaded tenders to train, validation and sealed test, one buyer per split.

    Re-running with more tenders keeps every earlier assignment, so the test set
    only grows.
    """
    import secrets  # noqa: PLC0415

    from zeal.corpus.split import SPLITS, Split, assign, read_manifest  # noqa: PLC0415

    existing = Split.model_validate_json(out.read_text()) if out.exists() else None
    split = assign(
        read_manifest(manifest),
        salt=salt or (existing.salt if existing else secrets.token_hex(8)),
        existing=existing,
    )
    out.write_text(split.model_dump_json(indent=2), encoding="utf-8")
    counts = split.counts()
    console.print(" · ".join(f"{s} {counts[s]}" for s in SPLITS) + f" → {out}")


@corpus.command("manifest")
def corpus_manifest(
    raw_dir: Annotated[Path, typer.Argument(exists=True, file_okay=False)],
    leads: Annotated[
        Path, typer.Option(exists=True, dir_okay=False, help="CSV from `corpus find`")
    ],
    out: Annotated[Path, typer.Option("--out", "-o", help="Manifest to write")] = Path(
        "manifest.csv"
    ),
) -> None:
    """Find the joinery CCTP and DPGF of each downloaded DCE (one folder per idweb).

    Archives are listed, not unpacked: only the chosen documents are copied
    into ``<idweb>/selected``.
    """
    import csv  # noqa: PLC0415

    from zeal.corpus.boamp import _lot_number  # noqa: PLC0415
    from zeal.corpus.dce import MANIFEST_COLUMNS, inspect_case  # noqa: PLC0415

    with leads.open(newline="", encoding="utf-8") as f:
        by_id = {row["idweb"]: row for row in csv.DictReader(f)}
    rows = []
    for case_dir in sorted(p for p in raw_dir.iterdir() if p.is_dir()):
        lead = by_id.get(case_dir.name, {})
        lots = lead.get("joinery_lots", "")
        numbers = {n for t in lots.split(" | ") if (n := _lot_number(t))}
        row = {
            "idweb": case_dir.name,
            "buyer": lead.get("buyer", ""),
            "departments": lead.get("departments", ""),
            "joinery_lots": lots,
        }
        row.update(inspect_case(case_dir, numbers))
        rows.append(row)
        console.print(f"{row['idweb']:<12} {row['status']:<13} {row['how']:<8} {row['cctp'][-70:]}")
    with out.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=MANIFEST_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    ok = sum(r["status"] == "ok" for r in rows)
    console.print(f"{ok}/{len(rows)} with a joinery CCTP → {out}")


@corpus.command("agree")
def corpus_agree(
    first: Annotated[Path, typer.Argument(exists=True, help="A key, or its case folder")],
    second: Annotated[Path, typer.Argument(exists=True, help="The same tender keyed again")],
    json_out: Annotated[
        Path | None, typer.Option("--json", help="Write the report as JSON.")
    ] = None,
) -> None:
    """How far two annotators agree on one tender: counts and scores only, no values."""
    from zeal.evaluation.agreement import CLEAR_RULE, agreement, load_key  # noqa: PLC0415

    report = agreement(load_key(first), load_key(second))
    if json_out is not None:
        json_out.write_text(report.model_dump_json(indent=2), encoding="utf-8")
    console.print(
        f"agreement (strict F1, mean of both ways) {report.f1:.3f} · "
        f"second on first {report.f1_second_on_first:.3f} · "
        f"first on second {report.f1_first_on_second:.3f} · "
        f"entries {report.first} and {report.second}"
    )
    table = Table(title=f"Fields, least agreed first (below {CLEAR_RULE} needs a clearer rule)")
    for col in ("Field", "First", "Second", "F1"):
        table.add_column(col)
    for name, fa in report.fields.items():
        style = "yellow" if fa.f1 < CLEAR_RULE else ""
        table.add_row(name, str(fa.first), str(fa.second), f"{fa.f1:.2f}", style=style)
    console.print(table)


@corpus.command("examples")
def corpus_examples(
    train_dir: Annotated[Path, typer.Argument(exists=True, file_okay=False)],
    out: Annotated[
        Path, typer.Option("--out", "-o", help="Examples to write (JSON), outside any repository")
    ] = Path("reader_examples.json"),
    count: Annotated[int, typer.Option(help="How many examples to pick")] = 4,
    max_chars: Annotated[int, typer.Option(help="Longest article to use")] = 1200,
) -> None:
    """Pick worked examples for the article reader from keyed train tenders.

    An example shows the reader an article and the values its key gives for the
    free-text fields. Only train tenders may give one: an example from a
    validation or test tender would put its key into the prompt that it scores.
    """
    from zeal.corpus.split import SEAL_FILE  # noqa: PLC0415
    from zeal.domain.spec import SpecField  # noqa: PLC0415
    from zeal.evaluation.harness import SOURCE_NAMES, Expected  # noqa: PLC0415
    from zeal.extraction.article_reader import (  # noqa: PLC0415
        EXAMPLES,
        Example,
        example_candidates,
        pick_examples,
    )
    from zeal.extraction.scope import focus_on_joinery  # noqa: PLC0415
    from zeal.ingest.chunking import chunk_document  # noqa: PLC0415
    from zeal.ingest.parsers import parse_document  # noqa: PLC0415

    if {"validation", "test"} & set(train_dir.resolve().parts) or (train_dir / SEAL_FILE).exists():
        raise typer.BadParameter("examples come from train tenders only", param_hint="TRAIN_DIR")
    settings = _settings(None, None)
    candidates: list[Example] = []
    cases = 0
    for case_dir in sorted(p for p in train_dir.iterdir() if p.is_dir()):
        source = next((case_dir / n for n in SOURCE_NAMES if (case_dir / n).exists()), None)
        key_file = case_dir / "expected.json"
        if source is None or not key_file.exists():
            continue
        cases += 1
        key: dict[SpecField, list[str]] = {}
        for entry in json.loads(key_file.read_text(encoding="utf-8"))["requirements"]:
            expected = Expected.model_validate(entry)
            if expected.value:
                key.setdefault(expected.field, []).append(expected.value)
        document, _ = parse_document(
            source.read_bytes(),
            source.name,
            parser=settings.parser,
            ocr=settings.ocr_enabled,
            ocr_language=settings.ocr_language,
        )
        chunks = chunk_document(document, max_chars=settings.chunk_max_chars)
        if settings.joinery_focus:
            chunks = focus_on_joinery(chunks).chunks
        candidates += example_candidates(case_dir.name, chunks, key, max_chars=max_chars)
    chosen = pick_examples(candidates, count)
    out.write_bytes(EXAMPLES.dump_json(chosen, indent=2))
    fields = sorted({k for e in chosen for k, values in e.output.items() if values})
    console.print(
        f"{len(candidates)} candidate articles in {cases} tenders; "
        f"{len(chosen)} examples from {len({e.case for e in chosen})} tenders → {out}"
    )
    console.print(f"fields shown: {', '.join(fields) or 'none'}")


if __name__ == "__main__":  # pragma: no cover
    app()
