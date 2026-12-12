"""Training data for the article reader, labelled by a teacher model.

Phase 3 teaches the small reader from a large one. The teacher, a model whose author
allows training on its answers, reads each public train tender whole and alone, without
the rules, and cites the passage of every value: ``label_cases`` runs it over a folder,
a free daily quota at a time. ``silver_records`` then makes each article the reader
would read into one record: its text and, for each free-text field, the teacher's
values in the article's own words. An article the teacher took nothing from is a record
too, with empty fields, so the student learns to leave such an article alone. A value
no article contains word for word is dropped and counted: the student learns to copy,
never to paraphrase.

Keys written with Claude stay evaluation keys: Anthropic's terms restrict training
models on its outputs, so a sheet or a teacher from Anthropic is refused.
"""

from __future__ import annotations

import json
import re
import unicodedata
from collections import Counter
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from pydantic import BaseModel, Field

from zelles.config import Settings
from zelles.domain.documents import Chunk
from zelles.domain.spec import Requirement, RequirementSource, SpecField, SpecSheet
from zelles.extraction.article_reader import (
    STOP,
    articles_to_read,
    instructions_for,
    keeps_span,
    render_prompt,
    template_for,
)
from zelles.ingest.cleaning import normalize_for_match
from zelles.llm.base import LLM

# Why a teacher value became no training span.
DROP_CAUSES = {
    "not_verbatim": "in no article word for word",
    "refused": "a span the reader would refuse",
    "unread_article": "only in articles the reader skips",
    "unknown_article": "citing an article this reading lacks",
}
_ANTHROPIC = re.compile(r"anthropic|claude", re.IGNORECASE)
_KEPT = re.compile(r"[\w*/.,%-]")


class SilverRecord(BaseModel):
    """One article the reader reads, and the teacher's spans for each free-text field."""

    case: str
    article: str = Field(description="The article's chunk id.")
    text: str
    output: dict[str, list[str]] = Field(description="Field -> spans, in the article's words.")
    offsets: dict[str, list[tuple[int, int]]] = Field(
        description="Field -> where each span starts and ends in the text."
    )
    teacher: str


@dataclass
class SilverStats:
    records: int = 0
    with_values: int = 0
    kept: Counter[str] = field(default_factory=Counter)  # spans, by field
    dropped: Counter[str] = field(default_factory=Counter)  # teacher values, by cause


def check_teacher(name: str) -> None:
    """Refuse a teacher whose answers may not train a model."""
    if _ANTHROPIC.search(name):
        msg = (
            f"{name} cannot be a teacher: labels written with Claude are evaluation keys, "
            "never training data"
        )
        raise ValueError(msg)


class _Folded:
    """An article folded as ``normalize_for_match`` folds a clean text, with the place in
    the article that each folded character comes from."""

    def __init__(self, text: str) -> None:
        chars: list[str] = []
        origin: list[int] = []
        for i, raw in enumerate(text):
            for c in unicodedata.normalize("NFKD", raw.lower()):
                if unicodedata.combining(c):
                    continue
                if _KEPT.match(c):
                    chars.append(c)
                    origin.append(i)
                elif chars and chars[-1] != " ":
                    chars.append(" ")
                    origin.append(i)
        if chars and chars[-1] == " ":
            chars.pop()
            origin.pop()
        self.text = "".join(chars)
        self.origin = origin

    def find(self, folded: str) -> tuple[int, int] | None:
        """Where the article states a value already folded, in the article's offsets."""
        at = self.text.find(folded) if folded else -1
        if at < 0:
            return None
        return self.origin[at], self.origin[at + len(folded) - 1] + 1


def own_words(text: str, value: str) -> tuple[int, int] | None:
    """Where a text states a value written in other case, accents or spacing; None when it
    does not contain it."""
    return _Folded(text).find(normalize_for_match(value))


def _teacher_values(sheet: SpecSheet, fields: Sequence[SpecField]) -> list[Requirement]:
    """The teacher's own values for the fields, once each: never a rule's."""
    wanted = set(fields)
    seen: set[tuple[SpecField, str]] = set()
    values: list[Requirement] = []
    for req in sheet.requirements:
        key = (req.field, normalize_for_match(req.value))
        if req.field in wanted and req.source == RequirementSource.LLM and key not in seen:
            seen.add(key)
            values.append(req)
    return values


def silver_records(
    case: str,
    chunks: Sequence[Chunk],
    sheet: SpecSheet,
    fields: Sequence[SpecField],
    stats: SilverStats,
) -> Iterator[SilverRecord]:
    """Each article the reader would read, with the teacher's values it states.

    A value goes to every article read that states it, as the reader would find it
    there, not only to the article the teacher cited: an article that states a value
    the training data leaves out would teach the student to skip it.
    """
    check_teacher(sheet.model)
    keys = [f.value for f in fields]
    values = _teacher_values(sheet, fields)
    wanted = [normalize_for_match(req.value) for req in values]
    placed: set[int] = set()
    found: set[int] = set()
    read = articles_to_read(chunks, fields)
    for chunk in read:
        folded = _Folded(chunk.text)
        output: dict[str, list[str]] = {k: [] for k in keys}
        offsets: dict[str, list[tuple[int, int]]] = {k: [] for k in keys}
        for n, req in enumerate(values):
            where = folded.find(wanted[n])
            if where is None:
                continue
            found.add(n)
            span = " ".join(chunk.text[where[0] : where[1]].split())
            if not keeps_span(req.field, chunk.text, span):
                continue
            placed.add(n)
            if span in output[req.field.value]:
                continue
            output[req.field.value].append(span)
            offsets[req.field.value].append(where)
            stats.kept[req.field.value] += 1
        stats.records += 1
        stats.with_values += any(output.values())
        yield SilverRecord(
            case=case,
            article=chunk.id,
            text=chunk.text,
            output=output,
            offsets=offsets,
            teacher=sheet.model,
        )
    read_ids = {c.id for c in read}
    known = {c.id for c in chunks}
    for n, req in enumerate(values):
        if n in placed:
            continue
        cited = req.citation.chunk_id if req.citation else ""
        if n in found:
            cause = "refused"
        elif cited and cited not in known:
            cause = "unknown_article"
        elif cited and cited not in read_ids:
            cause = "unread_article"
        else:
            cause = "not_verbatim"
        stats.dropped[cause] += 1


def training_pair(record: SilverRecord, fields: Sequence[SpecField]) -> dict[str, str]:
    """A record as NuExtract3 reads and answers it: the reader's prompt, without worked
    examples since the student learns the task, and the JSON it should write."""
    prompt = render_prompt(
        record.text, template=template_for(fields), instructions=instructions_for(fields)
    )
    answer = {f.value: record.output.get(f.value, []) for f in fields}
    completion = json.dumps(answer, ensure_ascii=False) + STOP[0]
    return {"case": record.case, "prompt": prompt, "completion": completion}


@dataclass
class LabelOutcome:
    case: str
    values: int = 0
    seconds: float = 0.0
    failed_calls: int = 0
    already: bool = False
    error: str = ""


async def label_cases(
    folder: Path,
    settings: Settings,
    save_to: Path,
    *,
    llm: LLM | None = None,
    limit: int | None = None,
) -> list[LabelOutcome]:
    """Run the teacher over each tender of a folder and save its sheets.

    The teacher reads each joinery lot whole and alone: no rule candidates in its
    prompt, no rule values in its sheet. A tender labelled before with every call
    answered is skipped, so a free daily quota labels a folder over several days, and
    the run stops at the first tender with a failed call, as the quota is then spent.
    A document with no text to read is reported and passed over.
    """
    from zelles.evaluation.harness import SOURCE_NAMES, finished_sheet, save_sheet  # noqa: PLC0415
    from zelles.llm.registry import create_llm  # noqa: PLC0415
    from zelles.pipeline import analyze, failed_groups  # noqa: PLC0415

    teacher = settings.model_copy(update={"rules_enabled": False, "llm_reader": "groups"})
    check_teacher(llm.name if llm else teacher.llm_model)
    model = llm or create_llm(teacher.llm_model, teacher)
    if model is None:
        raise ValueError("a teacher model is needed: pass one as provider:model")
    outcomes: list[LabelOutcome] = []
    labelled = 0
    try:
        for case_dir in sorted(p for p in folder.iterdir() if p.is_dir()):  # noqa: ASYNC240
            source = next((case_dir / n for n in SOURCE_NAMES if (case_dir / n).exists()), None)
            if source is None:
                continue
            if finished_sheet(save_to, case_dir.name) is not None:
                outcomes.append(LabelOutcome(case_dir.name, already=True))
                continue
            if limit is not None and labelled >= limit:
                break
            try:
                analysis = await analyze(
                    source.read_bytes(), source.name, settings=teacher, llm=model, summarize=False
                )
            except ValueError as exc:  # no text could be extracted
                outcomes.append(LabelOutcome(case_dir.name, error=str(exc)))
                continue
            sheet = analysis.sheet
            save_sheet(save_to, case_dir.name, sheet)
            labelled += 1
            failed = failed_groups(sheet.warnings)
            outcomes.append(
                LabelOutcome(
                    case_dir.name,
                    values=len(sheet.requirements),
                    seconds=sheet.usage.seconds or 0.0,
                    failed_calls=failed,
                )
            )
            if failed:
                break
    finally:
        if llm is None:
            await model.aclose()
    return outcomes
