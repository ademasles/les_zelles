"""End-to-end analysis: parse -> chunk -> index -> rules -> LLM -> verify -> merge -> graph.

The pipeline is the same for the API, the CLI, the MCP server and the eval
harness. It never needs a GPU and works with no LLM at all (rules only).
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path
from typing import Any

from zelles.config import Settings
from zelles.domain.documents import Chunk, ParsedDocument
from zelles.domain.spec import (
    FIELD_CATALOG,
    Requirement,
    RequirementStatus,
    SpecSheet,
    Usage,
)
from zelles.extraction.article_reader import (
    ArticleReader,
    PromptModel,
    combine_with_rules,
    load_examples,
    reader_fields,
)
from zelles.extraction.llm_extractor import CHARS_PER_TOKEN, LLMExtractor
from zelles.extraction.merge import merge_requirements
from zelles.extraction.prompts import SUMMARY_SYSTEM
from zelles.extraction.rules import extract_with_rules
from zelles.extraction.scope import Focus, focus_on_joinery
from zelles.extraction.tagger import Tagger, tag_fields
from zelles.extraction.verify import verify_requirement
from zelles.graph.knowledge import KnowledgeGraph, build_graph
from zelles.ingest.chunking import chunk_document
from zelles.ingest.parsers import parse_document
from zelles.ingest.title import detect_title
from zelles.llm.base import LLM, Completion, Embedder, LLMError, Message
from zelles.llm.pricing import CallPlan, planned_cost
from zelles.retrieval.index import DocumentIndex

log = logging.getLogger(__name__)

FAILED_GROUP = "LLM group "
# The estimator brief: the verified requirements, one line each, and a short answer.
SUMMARY_LINES = 120
SUMMARY_TOKENS = 600


def failed_groups(warnings: list[str]) -> int:
    """How many model calls of an analysis failed: their fields are missing."""
    return sum(w.startswith(FAILED_GROUP) for w in warnings)


Progress = Callable[[str, float, str], Awaitable[None]]


@dataclass(frozen=True)
class RunPlan:
    """The calls a model will make on a tender, counted before any is made."""

    model: str
    calls: list[CallPlan]
    cost_usd: float | None = None

    @property
    def input_tokens(self) -> int:
        return sum(c.input_tokens for c in self.calls)

    def cost(self) -> str:
        if self.cost_usd is None:
            return "cost unknown"
        if self.cost_usd == 0:
            return "no charge"
        return "under $0.01" if self.cost_usd < 0.01 else f"about ${self.cost_usd:.2f}"

    def describe(self) -> str:
        """'10 calls, about 31,200 tokens of prompt, about $0.12'."""
        tokens = self.input_tokens if self.input_tokens < 1_000 else round(self.input_tokens, -2)
        return f"{len(self.calls)} calls, about {tokens:,} tokens of prompt, {self.cost()}"

    def over(self, limit: float | None) -> str | None:
        """Why the run is not made, when it would break the cost limit; None when it keeps it."""
        if limit is None or (self.cost_usd is not None and self.cost_usd <= limit):
            return None
        why = (
            "its price is unknown (set ZELLES_LLM_PRICE_INPUT_PER_MTOK and "
            "ZELLES_LLM_PRICE_OUTPUT_PER_MTOK)"
            if self.cost_usd is None
            else f"this tender would cost {self.cost()}"
        )
        return (
            f"{self.model} did not read this tender: {why}, and the limit is ${limit:.2f} "
            "a tender (ZELLES_LLM_MAX_COST_USD)."
        )


def plan_reading(
    llm: LLM,
    chunks: list[Chunk],
    rule_reqs: list[Requirement],
    settings: Settings,
    *,
    summarize: bool = True,
) -> RunPlan:
    """The calls ``analyze`` will make with this model on the lot, in tokens and dollars.

    The prompts are counted as they will be sent; answers at their usual length, so a
    model that thinks before it answers costs more than planned.
    """
    if settings.llm_reader == "articles":
        try:
            calls = _article_reader(llm, settings).plan(chunks)
        except LLMError:
            calls = []  # the reading itself says why this model cannot read articles
    else:
        extractor = LLMExtractor(
            llm, top_k=settings.retrieval_top_k, concurrency=settings.llm_concurrency
        )
        calls = extractor.plan(chunks, rule_reqs)
        if summarize:
            calls.append(_summary_plan(rule_reqs))
    return RunPlan(llm.name, calls, planned_cost(getattr(llm, "price", None), calls))


def _summary_plan(rule_reqs: list[Requirement]) -> CallPlan:
    """The brief's call: its lines counted at the rules' average length."""
    lines = [len(f"- {FIELD_CATALOG[r.field].label}: {r.value}") for r in rule_reqs]
    average = sum(lines) / len(lines) if lines else 60
    sent = (len(SUMMARY_SYSTEM) + SUMMARY_LINES * average) / CHARS_PER_TOKEN
    return CallPlan(int(sent), SUMMARY_TOKENS)


async def _no_progress(stage: str, fraction: float, message: str) -> None:
    return None


@dataclass
class Analysis:
    document_id: str
    document: ParsedDocument
    chunks: list[Chunk]
    index: DocumentIndex
    sheet: SpecSheet
    graph: KnowledgeGraph
    rendition_pdf: bytes | None = None
    timings: dict[str, float] = field(default_factory=dict)


def document_id_for(data: bytes) -> str:
    """Content-addressed id: the same file always gets the same id (free caching)."""
    return hashlib.sha256(data).hexdigest()[:16]


def read_chunks(data: bytes, filename: str, settings: Settings) -> list[Chunk]:
    """Parse and split a document as ``analyze`` does, without extracting anything."""
    document, _ = parse_document(
        data,
        filename,
        parser=settings.parser,
        ocr=settings.ocr_enabled,
        ocr_language=settings.ocr_language,
    )
    return chunk_document(document, max_chars=settings.chunk_max_chars)


async def analyze(
    data: bytes,
    filename: str,
    *,
    settings: Settings,
    llm: LLM | None = None,
    embedder: Embedder | None = None,
    progress: Progress = _no_progress,
    summarize: bool = True,
) -> Analysis:
    timings: dict[str, float] = {}
    t0 = time.perf_counter()
    doc_id = document_id_for(data)

    await progress("parse", 0.05, "Reading the document")
    document, rendition = await _parse(data, filename, settings)
    timings["parse"] = time.perf_counter() - t0

    await progress(
        "chunk", 0.2, f"Splitting {document.page_count or 'unpaginated'} pages by article"
    )
    chunks = chunk_document(document, max_chars=settings.chunk_max_chars)
    if not chunks:
        raise ValueError("no text could be extracted from the document")

    await progress("index", 0.3, f"Indexing {len(chunks)} passages")
    t = time.perf_counter()
    index = await DocumentIndex.build(chunks, embedder)
    timings["index"] = time.perf_counter() - t

    await progress("rules", 0.4, "Extracting values with domain rules")
    focus, lot, rule_reqs = _rules_on_lot(chunks, settings)

    warnings = list(document.warnings)
    if focus and focus.lots:
        warnings.append(
            f"Read the joinery lots only ({', '.join(focus.lots)}) and the clauses "
            f"common to all lots; {focus.dropped} passages of other lots were skipped."
        )
    plan = plan_reading(llm, lot, rule_reqs, settings, summarize=summarize) if llm else None
    if plan is not None and (refused := plan.over(settings.llm_max_cost_usd)):
        warnings.append(refused)
        llm = None
    usage = Usage(cost_usd=0.0 if llm is None else None)
    llm_reqs: list[Requirement] = []
    if llm is not None and plan is not None:
        reading = (
            "the joinery articles" if settings.llm_reader == "articles" else "the specification"
        )
        await progress("llm", 0.5, f"Reading {reading} with {llm.name}: {plan.describe()}")
        t = time.perf_counter()
        llm_reqs, rule_reqs = await _read_with_model(
            llm,
            index=index,
            chunks=lot,
            rule_reqs=rule_reqs,
            settings=settings,
            usage=usage,
            warnings=warnings,
        )
        timings["llm"] = time.perf_counter() - t

    await progress("verify", 0.85, "Checking every value against the source")
    by_id = {c.id: c for c in chunks}
    verified = [verify_requirement(r, by_id) for r in llm_reqs]
    requirements = merge_requirements(rule_reqs, verified)

    sheet = SpecSheet(
        document_id=doc_id,
        filename=filename,
        title=detect_title(document),
        model=llm.name if llm else "rules",
        lots=sorted({c.lot for c in chunks if c.lot}),
        requirements=requirements,
        usage=usage,
        warnings=warnings,
    )

    # An extraction model cannot write prose: the brief needs the chat reader's model.
    if llm is not None and settings.llm_reader == "groups" and summarize and requirements:
        await progress("summary", 0.92, "Writing the estimator brief")
        sheet.summary = await _summarize(llm, sheet, usage)

    graph = build_graph(sheet, chunks)
    timings["total"] = time.perf_counter() - t0
    sheet.usage.seconds = timings["total"]
    await progress("done", 1.0, f"{len(requirements)} requirements extracted")
    return Analysis(doc_id, document, chunks, index, sheet, graph, rendition, timings)


async def estimate(
    data: bytes, filename: str, *, settings: Settings, llm: LLM, summarize: bool = True
) -> RunPlan:
    """What ``analyze`` would send this model for a document, without calling it."""
    document, _ = await _parse(data, filename, settings)
    chunks = chunk_document(document, max_chars=settings.chunk_max_chars)
    if not chunks:
        raise ValueError("no text could be extracted from the document")
    _, lot, rule_reqs = _rules_on_lot(chunks, settings)
    return plan_reading(llm, lot, rule_reqs, settings, summarize=summarize)


async def _parse(data: bytes, filename: str, settings: Settings) -> tuple[ParsedDocument, Any]:
    return await asyncio.to_thread(
        parse_document,
        data,
        filename,
        parser=settings.parser,
        ocr=settings.ocr_enabled,
        ocr_language=settings.ocr_language,
    )


def _rules_on_lot(
    chunks: list[Chunk], settings: Settings
) -> tuple[Focus | None, list[Chunk], list[Requirement]]:
    """The joinery lot the extraction reads, and what the rules find in it."""
    focus = focus_on_joinery(chunks) if settings.joinery_focus else None
    lot = focus.chunks if focus else chunks
    found = extract_with_rules(lot) if settings.rules_enabled else []
    if settings.tagger_dir is not None:
        tagger = _tagger(settings.tagger_dir, settings.tagger_fields)
        tagged = tagger.read(lot)
        kept = combine_with_rules(
            found, tagged, tagger.fields, keep_rules=settings.tagger_keeps_rules
        )
        found = kept + tagged
    return focus, lot, found


@cache
def _tagger(model_dir: Path, fields: str | None) -> Tagger:
    """The tagger, loaded once per process."""
    return Tagger(model_dir, tag_fields(fields))


async def _read_with_model(
    llm: LLM,
    *,
    index: DocumentIndex,
    chunks: list[Chunk],
    rule_reqs: list[Requirement],
    settings: Settings,
    usage: Usage,
    warnings: list[str],
) -> tuple[list[Requirement], list[Requirement]]:
    """The model's requirements, and the rules' once the model has answered for its fields."""
    if settings.llm_reader == "articles":
        reader = _article_reader(llm, settings)
        read = await reader.read(chunks)
        usage.add(read.usage)
        if read.errors:  # worded like a failed group, so a resumed eval reads it again
            warnings.append(
                f"{FAILED_GROUP}'articles' failed: {len(read.errors)} of {read.articles_read} "
                f"articles could not be read ({read.errors[0]})"
            )
        kept = combine_with_rules(
            rule_reqs, read.requirements, reader.fields, keep_rules=settings.reader_keeps_rules
        )
        return read.requirements, kept
    extractor = LLMExtractor(
        llm, top_k=settings.retrieval_top_k, concurrency=settings.llm_concurrency
    )
    llm_reqs: list[Requirement] = []
    for outcome in await extractor.extract(index, rule_reqs, chunks):
        usage.add(outcome.usage)
        llm_reqs.extend(outcome.requirements)
        if outcome.error:
            warnings.append(f"{FAILED_GROUP}'{outcome.group}' failed: {outcome.error}")
    return llm_reqs, rule_reqs


def _article_reader(llm: LLM, settings: Settings) -> ArticleReader:
    if not isinstance(llm, PromptModel):
        raise LLMError(
            f"{llm.name} takes chat messages only; the article reader needs a server that "
            "takes raw prompts (ollama, llamacpp, vllm, lmstudio, openai-compatible)"
        )
    examples = load_examples(settings.reader_examples) if settings.reader_examples else []
    return ArticleReader(
        llm,
        fields=reader_fields(settings.reader_fields),
        examples=examples,
        concurrency=settings.llm_concurrency,
    )


async def _summarize(llm: LLM, sheet: SpecSheet, usage: Usage) -> str | None:
    lines = [
        f"- {FIELD_CATALOG[r.field].label}: {r.value}" + (f" ({r.scope})" if r.scope else "")
        for r in sheet.requirements
        if r.status == RequirementStatus.VERIFIED
    ]
    try:
        result: Completion[Any] = await llm.complete(
            system=SUMMARY_SYSTEM,
            messages=[Message("user", "Requirements:\n" + "\n".join(lines[:SUMMARY_LINES]))],
            max_tokens=SUMMARY_TOKENS,
        )
    except LLMError as exc:
        log.warning("summary failed: %s", exc)
        return None
    usage.add(result.usage)
    return result.text.strip() or None
