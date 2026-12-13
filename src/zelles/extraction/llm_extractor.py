"""LLM extraction by field group, grounded on the passages the model reads.

When the joinery lot fits the model's context window, the model reads all of it: the
lot goes into a system prompt shared by every call (providers cache it) and each call
asks for a few fields. Extraction is exhaustive, and retrieval reads a fraction of a
long CCTP, so retrieved passages are only the fallback for small windows.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Sequence
from dataclasses import dataclass

from pydantic import BaseModel, Field

from zelles.domain.documents import Chunk
from zelles.domain.spec import (
    FIELD_CATALOG,
    Citation,
    Requirement,
    RequirementSource,
    SpecField,
    Usage,
)
from zelles.extraction.prompts import EXTRACTION_SYSTEM, extraction_task, format_passages
from zelles.extraction.verify import mentions_field
from zelles.llm.base import LLM, LLMError, Message
from zelles.llm.pricing import CallPlan
from zelles.retrieval.index import DocumentIndex

log = logging.getLogger(__name__)
F = SpecField

FIELD_GROUPS: dict[str, list[SpecField]] = {
    "materials": [F.FRAME_MATERIAL, F.OPENING_TYPE, F.PROFILE_SYSTEM, F.COLOR, F.FINISH],
    "glazing_thermal": [
        F.GLAZING_COMPOSITION,
        F.GLAZING_TYPE,
        F.SAFETY_GLAZING,
        F.SPACER,
        F.UW,
        F.UG,
        F.UJN,
        F.SW,
        F.TLW,
    ],
    "performance": [F.AEV, F.ACOUSTIC, F.SECURITY_CLASS, F.FIRE_RATING, F.HARDWARE],
    "equipment": [F.SHUTTERS, F.AIR_INLETS, F.ACCESSIBILITY, F.INSTALLATION],
    "compliance": [F.STANDARDS, F.CERTIFICATIONS, F.REGULATION],
}

# With the whole lot in a cached prompt, one call per small group costs little more than
# one per large group, and keeps each answer short and each field in view.
FINE_GROUPS: dict[str, list[SpecField]] = {
    "materials": [F.FRAME_MATERIAL, F.PROFILE_SYSTEM, F.OPENING_TYPE],
    "appearance": [F.COLOR, F.FINISH],
    "glazing": [F.GLAZING_COMPOSITION, F.GLAZING_TYPE, F.SAFETY_GLAZING, F.SPACER],
    "thermal": [F.UW, F.UG, F.UJN, F.SW, F.TLW],
    "performance": [F.AEV, F.ACOUSTIC, F.SECURITY_CLASS, F.FIRE_RATING],
    "hardware": [F.HARDWARE],
    "shutters": [F.SHUTTERS, F.AIR_INLETS],
    "installation": [F.INSTALLATION, F.ACCESSIBILITY],
    "standards": [F.STANDARDS],
    "compliance": [F.CERTIFICATIONS, F.REGULATION],
}

# When the model's window is unknown, only a short document is read whole.
WHOLE_DOCUMENT_CHARS = 24_000
MAX_CONTEXT_CHARS = 14_000
# French CCTP text runs at about 3.2 characters per token; keep room for the answer
# and the task.
CHARS_PER_TOKEN = 3
OUTPUT_RESERVE_TOKENS = 2048
TASK_RESERVE_CHARS = 3_000
# A window this large reads a whole lot with room to spare: small groups, long answers.
LARGE_CONTEXT_TOKENS = 64_000
WHOLE_LOT_OUTPUT_TOKENS = 16_000
# Answers to plan for, as measured on two train tenders read whole by a free model that
# reasons before it answers (December 2026): about 500 tokens a call, plus 2 tokens for
# each token of the text the calls read, shared among them. A model that answers without
# reasoning writes less, so a plan errs high.
ANSWER_BASE_TOKENS = 500
ANSWER_SHARE = 2.0


class ExtractedItem(BaseModel):
    field: str = Field(description="One of the requested field names.")
    value: str
    scope: str | None = None
    chunk_id: str
    quote: str


class ExtractionResult(BaseModel):
    items: list[ExtractedItem] = Field(default_factory=list)


@dataclass
class GroupOutcome:
    group: str
    requirements: list[Requirement]
    usage: Usage
    error: str | None = None


class LLMExtractor:
    def __init__(self, llm: LLM, *, top_k: int = 6, concurrency: int = 2) -> None:
        self.llm = llm
        self.top_k = top_k
        self.semaphore = asyncio.Semaphore(max(1, concurrency))
        self.whole_document_chars = WHOLE_DOCUMENT_CHARS
        self.max_context_chars = MAX_CONTEXT_CHARS
        self.large_context = False
        context_tokens: int | None = getattr(llm, "context_tokens", None)
        if context_tokens:
            self.large_context = context_tokens >= LARGE_CONTEXT_TOKENS
            reserve = WHOLE_LOT_OUTPUT_TOKENS if self.large_context else OUTPUT_RESERVE_TOKENS
            room = (context_tokens - reserve) * CHARS_PER_TOKEN
            room -= len(EXTRACTION_SYSTEM) + TASK_RESERVE_CHARS
            # A known window decides alone: a cloud model reads a 70-page lot whole.
            self.whole_document_chars = room
            self.max_context_chars = max(2_000, min(MAX_CONTEXT_CHARS, room))

    def _layout(self, read: list[Chunk]) -> tuple[bool, str, dict[str, list[SpecField]]]:
        """Whether the lot is read whole, the system prompt, and the field groups asked."""
        whole = sum(len(c.text) for c in read) <= self.whole_document_chars
        system = EXTRACTION_SYSTEM
        if whole:  # identical prefix for every group: providers can cache it
            system += "\n\nSOURCE DOCUMENT\n\n" + format_passages(read)
        return whole, system, FINE_GROUPS if whole and self.large_context else FIELD_GROUPS

    def plan(self, chunks: Sequence[Chunk], candidates: list[Requirement]) -> list[CallPlan]:
        """The calls ``extract`` makes on these chunks, in tokens, before any is made.

        Retrieved passages count at their limit, and answers at their usual length.
        """
        whole, system, groups = self._layout(list(chunks))
        shared = len(system) // CHARS_PER_TOKEN
        passages = 0 if whole else self.max_context_chars // CHARS_PER_TOKEN
        if whole:  # every call reads the lot: they share its answers
            text = sum(len(c.text) for c in chunks) / CHARS_PER_TOKEN / len(groups)
        else:
            text = passages
        cap = WHOLE_LOT_OUTPUT_TOKENS if whole and self.large_context else OUTPUT_RESERVE_TOKENS
        answer = min(int(ANSWER_BASE_TOKENS + ANSWER_SHARE * text), cap)
        plans: list[CallPlan] = []
        for n, fields in enumerate(groups.values()):
            task = extraction_task(fields, [c for c in candidates if c.field in fields])
            sent = shared + passages + len(task) // CHARS_PER_TOKEN
            if whole:  # the first call writes the lot to the cache, the others read it
                plans.append(
                    CallPlan(sent, answer, cached=shared if n else 0, written=0 if n else shared)
                )
            else:
                plans.append(CallPlan(sent, answer))
        return plans

    async def extract(
        self,
        index: DocumentIndex,
        candidates: list[Requirement],
        chunks: Sequence[Chunk] | None = None,
    ) -> list[GroupOutcome]:
        """Extract every field group from ``chunks`` (the joinery lot; default: all)."""
        read = list(chunks) if chunks is not None else index.chunks
        whole, system, groups = self._layout(read)
        allowed = {c.id for c in read}
        tasks = [
            self._run_group(
                name, fields, index, candidates, system=system, whole=whole, allowed=allowed
            )
            for name, fields in groups.items()
        ]
        if not whole:
            return list(await asyncio.gather(*tasks))
        # The first call writes the shared prefix to the provider's cache; the others,
        # started after it, read it back at a tenth of the price.
        first = await tasks[0]
        return [first, *await asyncio.gather(*tasks[1:])]

    async def _run_group(
        self,
        name: str,
        fields: list[SpecField],
        index: DocumentIndex,
        candidates: list[Requirement],
        *,
        system: str,
        whole: bool,
        allowed: set[str],
    ) -> GroupOutcome:
        group_candidates = [c for c in candidates if c.field in fields]
        prompt = extraction_task(fields, group_candidates)
        if not whole:
            passages = await self._passages(fields, index, group_candidates, allowed)
            prompt = f"PASSAGES\n\n{format_passages(passages)}\n\n{prompt}"
        max_tokens = WHOLE_LOT_OUTPUT_TOKENS if whole and self.large_context else None
        async with self.semaphore:
            try:
                result = await self.llm.complete(
                    system=system,
                    messages=[Message("user", prompt)],
                    schema=ExtractionResult,
                    max_tokens=max_tokens,
                )
            except LLMError as exc:
                log.warning("group %s failed: %s", name, exc)
                return GroupOutcome(name, [], Usage(), str(exc))
        allowed = {f.value for f in fields}
        requirements: list[Requirement] = []
        parsed = result.parsed or ExtractionResult()
        for item in parsed.items:
            if item.field not in allowed or not item.value.strip():
                continue
            if not mentions_field(SpecField(item.field), f"{item.quote} {item.scope or ''}"):
                log.debug("dropped %s = %r: quote is about another topic", item.field, item.value)
                continue
            requirements.append(
                Requirement(
                    field=SpecField(item.field),
                    value=item.value.strip(),
                    scope=(item.scope or None),
                    unit=FIELD_CATALOG[SpecField(item.field)].unit,
                    citation=Citation(chunk_id=item.chunk_id.strip("[] "), quote=item.quote),
                    source=RequirementSource.LLM,
                    confidence=0.7,
                )
            )
        return GroupOutcome(name, requirements, result.usage)

    async def _passages(
        self,
        fields: list[SpecField],
        index: DocumentIndex,
        candidates: list[Requirement],
        allowed: set[str],
    ) -> list[Chunk]:
        query = " ".join(term for f in fields for term in FIELD_CATALOG[f].search_terms)
        # Search the whole document, keep the passages of the lot being read.
        hits = await index.search(query, k=self.top_k * 3)
        hits = [h for h in hits if h.chunk.id in allowed][: self.top_k]
        by_id = {c.id: c for c in index.chunks}
        chosen: dict[str, Chunk] = {h.chunk.id: h.chunk for h in hits}
        for cand in candidates:  # always show the model where the rules found something
            if cand.citation and cand.citation.chunk_id in by_id:
                chosen.setdefault(cand.citation.chunk_id, by_id[cand.citation.chunk_id])
        ordered = sorted(chosen.values(), key=lambda c: c.index)
        out: list[Chunk] = []
        size = 0
        for chunk in ordered:
            if size + len(chunk.text) > self.max_context_chars and out:
                break
            out.append(chunk)
            size += len(chunk.text)
        return out
