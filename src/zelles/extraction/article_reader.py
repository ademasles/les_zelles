"""Read the free-text fields article by article with a small local extraction model.

Rules are near-perfect on codes and numbers but weak on prose: hardware parts,
shutter descriptions, installation methods. NuExtract3, a 4B extraction model,
reads one article at a time against a JSON template, with the annotation
guide's convention for each field as instructions and a few worked examples,
and copies spans from the text. A span the article does not contain is
dropped, so the reader can miss a value but cannot invent one.

The prompt is written here in the model's own format, its chat template
rendered for one text document with thinking off, and sent as a raw
completion: Ollama has no way to pass a template to the model's chat template.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol, runtime_checkable

from pydantic import BaseModel, TypeAdapter

from zelles.domain.documents import Chunk
from zelles.domain.spec import (
    FIELD_CATALOG,
    Citation,
    Requirement,
    RequirementSource,
    RequirementStatus,
    SpecField,
    Usage,
)
from zelles.extraction.rules import describes_existing, sentences
from zelles.extraction.verify import mentions_field
from zelles.ingest.cleaning import normalize_for_match
from zelles.llm.base import Completion, LLMError
from zelles.llm.pricing import CallPlan
from zelles.retrieval.text import comparable

log = logging.getLogger(__name__)
F = SpecField

# The annotation guide's convention for each free-text field, as the model's instructions.
FIELD_RULES: dict[SpecField, str] = {
    F.HARDWARE: "one entry per part named (handle, hinge, lock, closer, strike, crémone, "
    "paumelle, ferme-porte), the part with the words that identify it (model, maker, finish, "
    "function), cut at the first clause that adds another part or a location; window motors "
    "and door drives too; PMR handle heights are accessibility",
    F.SHUTTERS: "every shutter, blind and sun protection supplied, with its box, slats, "
    "controls (motor, crank, weather station) and named products: volet roulant, coffre "
    "tunnel, manœuvre électrique; a box Uc or gtot as written; not the acoustic rating of "
    "the box",
    F.INSTALLATION: "how the joinery is fitted: pose en applique, pose en tunnel, rénovation "
    "sur dormant existant, dépose totale, pre-frames, flashings, sealing, fixings; not site "
    "logistics",
    F.FINISH: "thermolaqué, anodisé, plaxé, peinture, wood species and stain, Qualicoat; not "
    "the colour, not the finish of hardware",
    F.PROFILE_SYSTEM: "the named range (maker and range), the reference named in an "
    "equivalence clause, wood profile shapes, petits bois, a frame-only Uf, a door's "
    "durability class; not the supplier alone",
    F.REGULATION: "frameworks: RE2020, RT existant, ERP, sismique, heritage constraints (ABF, "
    "Monuments Historiques, site classé), regulation articles (CO 48); not standards (NF, EN, "
    "DTU)",
    F.GLAZING_TYPE: "double vitrage, faible émissivité, argon, contrôle solaire, a glass Sg, "
    "TL or RL as written; not the build-up (4/16/4)",
    F.SAFETY_GLAZING: "44.2, SP10, P2A, feuilleté, trempé",
    F.ACCESSIBILITY: "PMR requirements, one entry each: threshold height, handle height and "
    "type, glazing markings, operating force",
    F.OPENING_TYPE: "how an opening opens, one entry per type as written: oscillo-battant, "
    "coulissant, châssis fixe, soufflet, porte à 2 vantaux; smoke-vent sashes with their "
    "mechanism; not the item's full description or its shape",
    F.AIR_INLETS: "type, airflow module, acoustic rating, hygroréglable, also inlets another "
    "lot supplies that this lot fits; not the building's ventilation system",
}
READER_FIELDS: tuple[SpecField, ...] = tuple(FIELD_RULES)
GENERAL_RULE = (
    "Only what binds this joinery lot. Copy the words of the text, cut to the shortest span "
    "that identifies the value; one entry per distinct value. Leave out general sentences, "
    "quotes of regulations that set no value, other lots' work, interior doors, and existing "
    "joinery that is only described."
)
STOP = ("<|im_end|>",)
# French text runs to about 3.5 characters a token; 3 errs on the side of a shorter prompt.
CHARS_PER_TOKEN = 3.0
# An article's answer, to plan for: the silver answers run to about 70 tokens.
ANSWER_TOKENS = 100
_JSON = re.compile(r"\{.*\}", re.DOTALL)


@runtime_checkable
class PromptModel(Protocol):
    """A model server that continues a prompt written in the model's own format."""

    name: str

    async def generate(
        self, prompt: str, *, max_tokens: int | None = None, stop: Sequence[str] = ()
    ) -> Completion[BaseModel]: ...


class Example(BaseModel):
    """A worked example: an article and the values its key gives for the reader's fields."""

    text: str
    output: dict[str, list[str]]
    case: str = ""


EXAMPLES = TypeAdapter(list[Example])


def load_examples(path: Path) -> list[Example]:
    return EXAMPLES.validate_json(path.read_bytes())


def reader_fields(names: str | None) -> tuple[SpecField, ...]:
    """The fields named in a comma-separated list, all of them when it is empty."""
    if not names:
        return READER_FIELDS
    chosen = tuple(SpecField(n.strip()) for n in names.split(",") if n.strip())
    if unknown := [f.value for f in chosen if f not in FIELD_RULES]:
        msg = f"the article reader has no rule for {', '.join(unknown)}"
        raise ValueError(msg)
    return chosen


def template_for(fields: Sequence[SpecField]) -> str:
    return json.dumps({f.value: ["verbatim-string"] for f in fields}, indent=4)


def instructions_for(fields: Sequence[SpecField]) -> str:
    return "\n".join([GENERAL_RULE, *(f"{f.value}: {FIELD_RULES[f]}." for f in fields)])


def render_prompt(
    text: str, *, template: str, instructions: str, examples: Sequence[Example] = ()
) -> str:
    """NuExtract3's chat template, rendered for one text document with thinking off.

    Examples are the template's developer messages: an input, then its expected
    output. The template closes the examples block only when they come last, so
    with the document after them it writes no end marker, and neither does this.
    """
    parts = [
        "<|im_start|>user\n",
        "【task】structured\n",
        f"【template_start】{template}【template_end】\n",
    ]
    if instructions:
        parts.append(f"【instructions_start】{instructions}【instructions_end】\n")
    if examples:
        parts.append("【examples_start】\n")
    for example in examples:
        output = json.dumps(example.output, ensure_ascii=False)
        parts.append(f"【example_input_start】{example.text.strip()}【example_input_end】\n")
        parts.append(f"【example_output_start】{output}【example_output_end】\n")
    parts += [
        "【document_start】\n",
        f"{text.strip()}\n",
        "【document_end】<|im_end|>\n",
        "<|im_start|>assistant\n<think>\n\n</think>\n\n",
    ]
    return "".join(parts)


def parse_reply(text: str, keys: Sequence[str]) -> dict[str, list[str]]:
    """The model's JSON, keeping only template keys and string values."""
    found = _JSON.search(text)
    if not found:
        return {}
    try:
        data = json.loads(found.group(0))
    except json.JSONDecodeError:
        return {}
    if not isinstance(data, dict):
        return {}
    out: dict[str, list[str]] = {}
    for key, values in data.items():
        if key not in keys:
            continue
        items = values if isinstance(values, list) else [values]
        out[key] = [v.strip() for v in items if isinstance(v, str) and v.strip()]
    return out


def worth_reading(chunk: Chunk, fields: Sequence[SpecField]) -> bool:
    """Skip articles that use none of the fields' vocabulary: most of a CCTP is site logistics."""
    return any(mentions_field(f, chunk.text) for f in fields)


def _sentence_with(text: str, span: str) -> str:
    folded = normalize_for_match(span)
    for start, end in sentences(text):
        sentence = text[start:end].strip()
        if folded in normalize_for_match(sentence):
            return sentence
    return span


# Lines that state no requirement: a table of contents, a list of standards.
_CONTENTS_LINE = re.compile(r"\.{4,}\s*\d+\s*$|\s\d{1,3}\s*$")
_REFERENCE_LINE = re.compile(
    r"^\W*(?:NF\b|N\.\s?F\.|EN\s?\d|ISO\s?\d|D\.?\s?T\.?\s?U\b|XP\b|FD\b|[PBA]\s?\d{2}[.\-]\d)"
)
# A finish said of hardware, or a smoke vent named PMR, is not what the field means.
_FIELD_EXCLUDES: dict[SpecField, re.Pattern[str]] = {
    F.FINISH: re.compile(
        r"ferme-?\s?portes?|poignées?|paumelles?|quincaillerie|béquilles?|laiton|visserie", re.I
    ),
    F.ACCESSIBILITY: re.compile(r"désenfumage|exutoires?|\bDENFC\b", re.I),
}


# Spans that name no value of their field, matched whole on the folded span: the field's own
# name ("entrées d'air"), and for profile_system an opening type, which the guide files apart.
_EMPTY_VALUES: dict[SpecField, re.Pattern[str]] = {
    F.AIR_INLETS: re.compile(r"(?:les |des )?entrees? d air"),
    F.INSTALLATION: re.compile(
        r"(?:la |les )?(?:fourniture et (?:la )?)?(?:pose|mise en (?:œ|oe)uvre)"
        r"(?: des (?:menuiseries|ouvrages)(?: exterieures)?)?"
    ),
    F.HARDWARE: re.compile(r"(?:la |les )?quincailleries?"),
    F.GLAZING_TYPE: re.compile(r"(?:les? )?vitrages?"),
    F.FINISH: re.compile(r"(?:la |les )?finitions?"),
    F.PROFILE_SYSTEM: re.compile(
        r"(?:les? )?(?:profiles?|gammes?|menuiseries?)"
        r"|(?:(?:ouvrants?|chassis|parties?|vantaux?) )?(?:fixes?|a la francaise"
        r"|oscillo-?battants?|coulissants?|a soufflets?|basculants?|pivotants?|a galandage)"
    ),
}
# The guide gives these values to another field: safety glass, and PMR.
_OTHER_FIELD: dict[SpecField, SpecField] = {
    F.GLAZING_TYPE: F.SAFETY_GLAZING,
    F.REGULATION: F.ACCESSIBILITY,
}


def names_value(spec_field: SpecField, span: str) -> bool:
    """Whether a span is a value of its field: not a standard's code, which is the standards
    field's, not the field's bare name, and not a value the guide gives another field."""
    if _REFERENCE_LINE.match(span):
        return False
    empty = _EMPTY_VALUES.get(spec_field)
    if empty is not None and empty.fullmatch(normalize_for_match(span)):
        return False
    other = _OTHER_FIELD.get(spec_field)
    return other is None or mentions_field(spec_field, span) or not mentions_field(other, span)


def _line_of(text: str, span: str) -> str:
    folded = normalize_for_match(span)
    return next((line for line in text.splitlines() if folded in normalize_for_match(line)), "")


def _states_requirement(spec_field: SpecField, line: str) -> bool:
    if _CONTENTS_LINE.search(line) or _REFERENCE_LINE.search(line):
        return False
    exclude = _FIELD_EXCLUDES.get(spec_field)
    return exclude is None or not exclude.search(line)


def spans_to_requirements(chunk: Chunk, reply: dict[str, list[str]]) -> list[Requirement]:
    """Keep the spans the article really contains, one requirement each."""
    body = normalize_for_match(chunk.text)
    seen: set[tuple[SpecField, str]] = set()
    out: list[Requirement] = []
    for key, values in reply.items():
        spec_field = SpecField(key)
        for value in values:
            folded = normalize_for_match(value)
            if len(folded) < 2 or folded not in body or (spec_field, folded) in seen:
                continue
            if not names_value(spec_field, value.strip()):
                continue
            if not _states_requirement(spec_field, _line_of(chunk.text, value)):
                continue
            seen.add((spec_field, folded))
            out.append(
                Requirement(
                    field=spec_field,
                    value=" ".join(value.split()),
                    unit=FIELD_CATALOG[spec_field].unit,
                    scope=chunk.scope,
                    citation=Citation(
                        chunk_id=chunk.id,
                        quote=_sentence_with(chunk.text, value),
                        locator=chunk.locator(),
                        match_score=1.0,
                    ),
                    source=RequirementSource.LLM,
                    status=RequirementStatus.VERIFIED,
                    confidence=0.7,
                )
            )
    return out


@dataclass
class ReaderOutcome:
    requirements: list[Requirement]
    usage: Usage = field(default_factory=Usage)
    articles_read: int = 0
    errors: list[str] = field(default_factory=list)


class ArticleReader:
    def __init__(
        self,
        llm: PromptModel,
        *,
        fields: Sequence[SpecField] = READER_FIELDS,
        examples: Sequence[Example] = (),
        concurrency: int = 1,
        max_tokens: int = 1024,
    ) -> None:
        self.llm = llm
        self.fields = tuple(fields)
        self.keys = [f.value for f in self.fields]
        self.template = template_for(self.fields)
        self.instructions = instructions_for(self.fields)
        # Each example answers for the fields read here, and only those; one that states
        # none of them would only spend the window.
        self.examples = [
            Example(text=e.text, output={k: e.output.get(k, []) for k in self.keys}, case=e.case)
            for e in examples
            if any(e.output.get(k) for k in self.keys)
        ]
        self.semaphore = asyncio.Semaphore(max(1, concurrency))
        self.max_tokens = max_tokens
        self.context_tokens: int | None = getattr(llm, "context_tokens", None)

    def examples_for(self, chunks: Sequence[Chunk]) -> list[Example]:
        """The examples not taken from this document: its own key would leak into its score."""
        document = normalize_for_match("\n".join(c.text for c in chunks))
        return [e for e in self.examples if normalize_for_match(e.text)[:300] not in document]

    def chosen(self, chunks: Sequence[Chunk]) -> list[Chunk]:
        """The articles worth a call: new work that may state one of the fields."""
        return [c for c in chunks if not describes_existing(c) and worth_reading(c, self.fields)]

    def plan(self, chunks: Sequence[Chunk]) -> list[CallPlan]:
        """The calls ``read`` makes on these chunks, in tokens, before any is made."""
        examples = self.examples_for(chunks)
        return [
            CallPlan(int(len(self.prompt_for(c, examples)) / CHARS_PER_TOKEN), ANSWER_TOKENS)
            for c in self.chosen(chunks)
        ]

    async def read(self, chunks: Sequence[Chunk]) -> ReaderOutcome:
        examples = self.examples_for(chunks)
        chosen = self.chosen(chunks)
        outcome = ReaderOutcome(requirements=[], articles_read=len(chosen))
        results = await asyncio.gather(*(self._read_one(c, examples, outcome) for c in chosen))
        seen: set[tuple[str, str, str]] = set()
        for reqs in results:
            for req in reqs:
                if req.dedupe_key() not in seen:  # a value repeated for another scope stays
                    seen.add(req.dedupe_key())
                    outcome.requirements.append(req)
        return outcome

    def prompt_for(self, chunk: Chunk, examples: Sequence[Example]) -> str:
        """The prompt, with examples dropped from the end while it would overflow the window.

        A local server cuts an overlong prompt from the start, which would lose the
        template; one example fewer costs much less.
        """
        kept = list(examples)
        while True:
            prompt = render_prompt(
                chunk.text, template=self.template, instructions=self.instructions, examples=kept
            )
            tokens = len(prompt) / CHARS_PER_TOKEN + self.max_tokens
            if not kept or self.context_tokens is None or tokens <= self.context_tokens:
                return prompt
            kept.pop()

    async def _read_one(
        self, chunk: Chunk, examples: Sequence[Example], outcome: ReaderOutcome
    ) -> list[Requirement]:
        prompt = self.prompt_for(chunk, examples)
        async with self.semaphore:
            try:
                reply = await self.llm.generate(prompt, max_tokens=self.max_tokens, stop=STOP)
            except LLMError as exc:
                log.warning("article %s failed: %s", chunk.id, exc)
                outcome.errors.append(f"{chunk.id}: {exc}")
                return []
        outcome.usage.add(reply.usage)
        return spans_to_requirements(chunk, parse_reply(reply.text, self.keys))


def combine_with_rules(
    rules: Sequence[Requirement],
    read: Sequence[Requirement],
    fields: Sequence[SpecField],
    *,
    keep_rules: bool = True,
) -> list[Requirement]:
    """The rules' values once the reader has answered for its fields.

    A rule value that a span of the same field contains, or that contains the span, is
    the same requirement in other words: the span stands for it, so the rule value goes.
    Any other rule value stays, so an article the reader skipped or answered empty loses
    nothing; without ``keep_rules`` the reader alone answers for its fields.
    """
    reader_fields = set(fields)
    spans: dict[SpecField, list[str]] = {}
    for req in read:
        spans.setdefault(req.field, []).append(comparable(req.value))
    kept: list[Requirement] = []
    for req in rules:
        if req.field in reader_fields:
            if not keep_rules:
                continue
            value = comparable(req.value)
            if any(value in span or span in value for span in spans.get(req.field, [])):
                continue
        kept.append(req)
    return kept


def example_candidates(
    case: str,
    chunks: Sequence[Chunk],
    key: dict[SpecField, list[str]],
    *,
    max_chars: int,
) -> Iterator[Example]:
    """Articles of a keyed tender that hold some of its key's free-text values."""
    for chunk in chunks:
        if len(chunk.text) > max_chars or describes_existing(chunk):
            continue
        body = normalize_for_match(chunk.text)
        output = {f.value: [v for v in key.get(f, []) if _inside(v, body)] for f in READER_FIELDS}
        if any(output.values()):
            yield Example(text=chunk.text, output=output, case=case)


def _inside(value: str, body: str) -> bool:
    folded = normalize_for_match(value)
    return len(folded) >= 2 and folded in body


def pick_examples(candidates: Sequence[Example], count: int) -> list[Example]:
    """A few examples that cover the most fields, from as many tenders as possible."""
    pool = list(candidates)
    chosen: list[Example] = []
    covered: set[str] = set()
    cases: set[str] = set()

    def gain(example: Example) -> tuple[int, bool, int, int]:
        fields = {k for k, values in example.output.items() if values}
        values = sum(len(v) for v in example.output.values())
        return (len(fields - covered), example.case not in cases, values, -len(example.text))

    while pool and len(chosen) < count:
        best = max(pool, key=gain)
        pool.remove(best)
        chosen.append(best)
        covered |= {k for k, values in best.output.items() if values}
        cases.add(best.case)
    return chosen
