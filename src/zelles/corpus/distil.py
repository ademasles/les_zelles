"""Training data for the article reader, labelled by a teacher model.

Phase 3 teaches the small reader from a large one. The teacher, a model whose author
allows training on its answers, reads each public train tender whole and alone, without
the rules, and cites the passage of every value: ``label_cases`` runs it over a folder,
a free daily quota at a time. ``silver_records`` then makes each article the reader
would read into one record: its text and, for each free-text field, the teacher's
values in the article's own words. An article the teacher took nothing from is a record
too, with empty fields, so the student learns to leave such an article alone.

The student learns to copy, never to paraphrase. A value no article contains word for
word, such as a hardware part joined to its maker as the annotation guide writes it, is
taken in the words of the article it cites, when that article holds all its words
within a few more. A value still not found is dropped and counted, and the article it
cites is left out: kept with that value missing, it would teach the student to skip
what the article states.

Anthropic's terms restrict training models on its outputs, so a sheet or a teacher from
an Anthropic model is refused.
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
    "not_verbatim": "reworded beyond the words of its article",
    "refused": "a span the reader would refuse",
    "left_out": "only in articles left out",
    "unread_article": "only in articles the reader skips",
    "unknown_article": "citing an article this reading lacks",
}
_ANTHROPIC = re.compile(r"anthropic|claude", re.IGNORECASE)
_KEPT = re.compile(r"[\w*/.,%-]")
# A folded word, a hyphen splitting it as a space does ("oscillo-battant").
_WORD = re.compile(r"[^ -]+")
# How many words a span taken in the article's words may add to the teacher's value.
MAX_EXTRA_WORDS = 3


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
    snapped: int = 0  # teacher values taken in the words of the article they cite
    left_out: int = 0  # articles left out, as the teacher's value there was dropped


def check_teacher(name: str) -> None:
    """Refuse a teacher whose answers may not train a model."""
    if _ANTHROPIC.search(name):
        msg = (
            f"{name} cannot be a teacher: Anthropic's terms restrict training models on its "
            "outputs, so its labels are evaluation keys, never training data"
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

    def covering(self, folded: str, extra: int = MAX_EXTRA_WORDS) -> str | None:
        """The shortest run of the article's words that holds every word of a folded
        value, in any order, with at most ``extra`` words more, folded as the value is."""
        need = Counter(bare for bare, _, _ in map(_bare, _WORD.finditer(folded)) if bare)
        if not need:
            return None
        words = [word for word in map(_bare, _WORD.finditer(self.text)) if word[0]]
        longest = sum(need.values()) + extra
        best: tuple[int, int] | None = None
        for i, (first, _, _) in enumerate(words):
            if first not in need:
                continue
            have: Counter[str] = Counter()
            for j in range(i, min(len(words), i + longest)):
                have[words[j][0]] += 1
                if have >= need:
                    if best is None or j - i < best[1] - best[0]:
                        best = (i, j)
                    break
        if best is None:
            return None
        return self.text[words[best[0]][1] : words[best[1]][2]]


def _bare(match: re.Match[str]) -> tuple[str, int, int]:
    """A folded word without the commas and full stops around it, and where it lies."""
    word = match.group()
    bare = word.strip(".,")
    start = match.start() + len(word) - len(word.lstrip(".,"))
    return bare, start, start + len(bare)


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


@dataclass
class _Seen:
    """What placing a tender's teacher values saw, to say why one was dropped."""

    known: set[str]  # the tender's articles
    read: set[str]  # the articles the reader reads
    found: set[int] = field(default_factory=set)  # values stated in an article read
    refused: set[int] = field(default_factory=set)  # values the reader would refuse


def _snap(wanted: list[str], cited: Sequence[str], folded: dict[str, _Folded]) -> set[int]:
    """Put each value stated nowhere word for word in the words of the article it cites,
    where that article holds them: the values changed."""
    snapped: set[int] = set()
    for n, text in enumerate(wanted):
        article = folded.get(cited[n])
        if article is None or any(f.find(text) for f in folded.values()):
            continue
        words = article.covering(text)
        if words is not None:
            wanted[n] = words
            snapped.add(n)
    return snapped


def _drop_cause(n: int, cited: str, seen: _Seen) -> str:
    """Why a teacher value became no training span."""
    if n in seen.refused:
        return "refused"
    if n in seen.found:
        return "left_out"
    if cited and cited not in seen.known:
        return "unknown_article"
    if cited and cited not in seen.read:
        return "unread_article"
    return "not_verbatim"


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
    the training data leaves out would teach the student to skip it. For the same
    reason, an article whose cited value cannot be found in its words is left out.
    """
    check_teacher(sheet.model)
    keys = [f.value for f in fields]
    values = _teacher_values(sheet, fields)
    read = articles_to_read(chunks, fields)
    folded = {chunk.id: _Folded(chunk.text) for chunk in read}
    cited = [req.citation.chunk_id if req.citation else "" for req in values]
    wanted = [normalize_for_match(req.value) for req in values]
    snapped = _snap(wanted, cited, folded)
    places: dict[str, dict[int, tuple[int, int]]] = {}
    for chunk in read:
        here = places[chunk.id] = {}
        for n, text in enumerate(wanted):
            where = folded[chunk.id].find(text)
            if where is not None:
                here[n] = where
    seen = _Seen(known={c.id for c in chunks}, read=set(folded))
    seen.found = {n for here in places.values() for n in here}
    left_out = {cited[n] for n in range(len(values)) if n not in seen.found}
    placed: set[int] = set()
    for chunk in read:
        if chunk.id in left_out:
            stats.left_out += 1
            continue
        output: dict[str, list[str]] = {k: [] for k in keys}
        offsets: dict[str, list[tuple[int, int]]] = {k: [] for k in keys}
        for n, where in places[chunk.id].items():
            req = values[n]
            span = " ".join(chunk.text[where[0] : where[1]].split())
            if not keeps_span(req.field, chunk.text, span):
                seen.refused.add(n)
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
    stats.snapped += len(placed & snapped)
    for n in range(len(values)):
        if n not in placed:
            stats.dropped[_drop_cause(n, cited[n], seen)] += 1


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
