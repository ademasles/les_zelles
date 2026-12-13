"""Score answers to an estimator's questions about a tender: right, and cited where it says so.

Layout: next to a case's ``expected.json``, ``questions.json`` holds questions an
estimator asks about that tender, each with the reference answer, the terms a
right answer must contain, and the tender's own words that support it::

    {"questions": [
      {"id": "q01", "question": "Quel Uw maximal pour les fenêtres ?", "kind": "value",
       "answer": "Uw ≤ 1,3 W/m².K", "must": ["1,3"], "evidence": ["Uw ≤ 1,3 W/m².K"]},
      {"id": "q02", "question": "La dépose des menuiseries existantes est-elle au lot ?",
       "kind": "absent", "answer": "Le CCTP n'en parle pas."}
    ]}

``kind`` is ``yes``, ``no``, ``value`` or ``absent`` (the tender does not say).
An answer opens with a short verdict: "oui", "non", "non précisé", or the value.
It is right when the verdict fits the kind and every ``must`` term appears in
the answer, folded as the extraction scorer folds values, with an AEV class's
star dropped (``A*4`` = ``A4``; a nested list gives alternatives). It is cited when it names a passage that holds one of the
evidence quotes and no passage that does not exist. A question passes when its
answer is right and, unless the tender says nothing, cited: the share of
questions that pass is the gate of the question agent.
"""

from __future__ import annotations

import json
import math
import re
import time
from collections.abc import Awaitable, Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel, Field, model_validator

from zelles import __version__
from zelles.config import Settings
from zelles.domain.documents import Chunk
from zelles.evaluation.harness import SOURCE_NAMES, git_commit, keys_digest
from zelles.extraction.verify import FUZZY_THRESHOLD, locate_quote
from zelles.llm.base import LLM, LLMError
from zelles.llm.registry import create_embedder, create_llm
from zelles.retrieval.text import comparable

if TYPE_CHECKING:
    from zelles.agent.loop import ToolCalls
    from zelles.pipeline import Analysis

QUESTIONS_FILE = "questions.json"
SCORER_VERSION = "2"

Kind = Literal["yes", "no", "value", "absent"]

_ABSENT = re.compile(
    r"^(?:non precise|non indique|non mentionne|non specifie|non renseigne|pas precise"
    r"|pas indique|pas mentionne|not stated|not specified|not mentioned|absent)\b"
)
_YES = re.compile(r"^(?:oui|yes)\b")
_NO = re.compile(r"^(?:non|no)\b")
_PASSAGE = re.compile(r"\b(c\d{4})\b")
# An AEV class is written A*4 or A4, E*7B or E7B, V*A2 or VA2: the star tells nothing.
_AEV_STAR = re.compile(r"(?<=[AEVaev])\s*\*\s*(?=[A-Ca-c]?\d)")


class Question(BaseModel):
    id: str
    question: str
    kind: Kind
    answer: str = Field(default="", description="The reference answer, for people.")
    must: list[str | list[str]] = Field(
        default_factory=list,
        description="Terms a right answer contains; a list gives alternatives.",
    )
    evidence: list[str] = Field(
        default_factory=list, description="The tender's own words that support the answer."
    )

    @model_validator(mode="after")
    def _checkable(self) -> Question:
        if self.kind == "value" and not self.must:
            raise ValueError(f"{self.id}: a value question needs `must` terms")
        if self.kind != "absent" and not self.evidence:
            raise ValueError(f"{self.id}: a stated answer needs `evidence` from the tender")
        return self


def load_questions(path: Path) -> list[Question]:
    data = json.loads(path.read_text(encoding="utf-8"))
    questions = [Question.model_validate(q) for q in data["questions"]]
    ids = [q.id for q in questions]
    if len(set(ids)) != len(ids):
        raise ValueError(f"{path}: question ids repeat")
    return questions


class Reply(BaseModel):
    """What an answerer said, whatever it is (the agent, the one-shot Q&A, a person)."""

    short: str = Field(default="", description="The verdict: oui, non, non précisé or the value.")
    text: str = ""
    cited: list[str] = Field(default_factory=list, description="Passage ids the answer names.")
    tool_calls: int = 0
    seconds: float = 0.0
    cost_usd: float | None = None
    stopped: str = Field(default="answer", description="'answer', 'max_steps' or 'error'.")
    tool_calls_mode: str = Field(
        default="", description="How the agent called tools: 'native' or 'json'."
    )


def verdict(short: str) -> Kind:
    """What a short answer says: yes, no, the tender does not say (absent), or a value."""
    folded = comparable(short).strip(" .:;,!")
    if not folded or _ABSENT.match(folded):
        return "absent"
    if _YES.match(folded):
        return "yes"
    if _NO.match(folded):
        return "no"
    return "value"


def cited_passages(text: str) -> list[str]:
    """Passage ids named in an answer, like ``[c0012]``, in order and once each."""
    return list(dict.fromkeys(_PASSAGE.findall(text)))


def _first_line(text: str) -> str:
    return next((line for line in text.splitlines() if line.strip()), "")


def fold_terms(text: str) -> str:
    """Text as ``must`` terms are matched: folded like key values, AEV stars dropped."""
    return comparable(_AEV_STAR.sub("", text))


def missing_terms(question: Question, reply: Reply) -> list[str]:
    """The ``must`` terms the answer lacks (none of a term's alternatives is there)."""
    said = fold_terms(f"{reply.short} {reply.text}")
    missing = []
    for term in question.must:
        options = [term] if isinstance(term, str) else term
        if not any(fold_terms(option) in said for option in options):
            missing.append(" | ".join(options))
    return missing


class QuestionResult(BaseModel):
    case: str
    id: str
    kind: Kind
    said: Kind
    right: bool
    cited: bool = Field(description="Names a passage holding an evidence quote, and no unknown id.")
    passed: bool
    reason: str = Field(
        default="",
        description="Why it failed: said, missing, unknown_passage, uncited or stopped.",
    )
    detail: str = Field(default="", description="What was said or missing; dropped when blind.")
    passages: list[str] = Field(default_factory=list)
    unknown_passages: list[str] = Field(default_factory=list)
    tool_calls: int = 0
    seconds: float = 0.0
    cost_usd: float | None = None
    stopped: str = "answer"
    question: str = ""
    answer: str = ""


def score_reply(
    case: str, question: Question, reply: Reply, chunks: Sequence[Chunk]
) -> QuestionResult:
    said = verdict(reply.short or _first_line(reply.text))
    verdict_ok = said != "absent" if question.kind == "value" else said == question.kind
    missing = missing_terms(question, reply)
    right = verdict_ok and not missing
    known = {c.id: c for c in chunks}
    unknown = [p for p in reply.cited if p not in known]
    holds = any(
        locate_quote(quote, known[p].text) >= FUZZY_THRESHOLD
        for p in reply.cited
        if p in known
        for quote in question.evidence
    )
    cited = holds and not unknown
    passed = right and (question.kind == "absent" or cited)
    reason, detail = "", ""
    if passed:
        pass
    elif reply.stopped != "answer":
        reason, detail = "stopped", reply.stopped
    elif not verdict_ok:
        reason, detail = "said", said
    elif missing:
        reason, detail = "missing", ", ".join(missing)
    elif unknown:
        reason, detail = "unknown_passage", ", ".join(unknown)
    else:
        reason = "uncited"
    return QuestionResult(
        case=case,
        id=question.id,
        kind=question.kind,
        said=said,
        right=right,
        cited=cited,
        passed=passed,
        reason=reason,
        detail=detail,
        passages=list(reply.cited),
        unknown_passages=unknown,
        tool_calls=reply.tool_calls,
        seconds=round(reply.seconds, 2),
        cost_usd=reply.cost_usd,
        stopped=reply.stopped,
        question=question.question,
        answer=f"{reply.short} | {reply.text}" if reply.short else reply.text,
    )


def wilson(passed: int, total: int, z: float = 1.96) -> tuple[float, float]:
    """95 % Wilson interval of a pass rate."""
    if total == 0:
        return (0.0, 0.0)
    p = passed / total
    centre = (p + z * z / (2 * total)) / (1 + z * z / total)
    half = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / (1 + z * z / total)
    return (max(0.0, centre - half), min(1.0, centre + half))


class QuestionManifest(BaseModel):
    """What produced a score, so two numbers can be told apart months later."""

    scorer_version: str = SCORER_VERSION
    package_version: str = __version__
    git_commit: str | None = None
    questions_sha256: str
    cases: int
    questions: int
    model: str
    answerer: str
    tool_calls: str | None = Field(
        default=None, description="How the agent called tools: native, json or both."
    )
    embedding_model: str
    started_at: datetime


class KindCounts(BaseModel):
    total: int = 0
    right: int = 0
    passed: int = 0


class QuestionReport(BaseModel):
    manifest: QuestionManifest
    results: list[QuestionResult]
    total: int
    right: int
    passed: int
    pass_rate: float
    pass_ci: tuple[float, float]
    right_rate: float
    kinds: dict[str, KindCounts]
    tool_calls: float = Field(description="Mean tool calls a question.")
    seconds: float = Field(description="Mean seconds a question.")
    cost_usd: float | None = None

    def blinded(self) -> QuestionReport:
        """Counts only: no case names, questions or answers (for a held-out set)."""
        names: dict[str, str] = {}
        results = [
            r.model_copy(
                update={
                    "case": names.setdefault(r.case, f"case {len(names) + 1}"),
                    "question": "",
                    "answer": "",
                    "detail": "",
                    "passages": [],
                    "unknown_passages": [],
                }
            )
            for r in self.results
        ]
        return self.model_copy(update={"results": results})


def summarize(results: Sequence[QuestionResult], manifest: QuestionManifest) -> QuestionReport:
    total = len(results)
    passed = sum(r.passed for r in results)
    right = sum(r.right for r in results)
    kinds: dict[str, KindCounts] = {}
    for r in results:
        counts = kinds.setdefault(r.kind, KindCounts())
        counts.total += 1
        counts.right += r.right
        counts.passed += r.passed
    costs = [r.cost_usd for r in results if r.cost_usd is not None]
    return QuestionReport(
        manifest=manifest,
        results=list(results),
        total=total,
        right=right,
        passed=passed,
        pass_rate=passed / total if total else 0.0,
        pass_ci=wilson(passed, total),
        right_rate=right / total if total else 0.0,
        kinds=dict(sorted(kinds.items())),
        tool_calls=sum(r.tool_calls for r in results) / total if total else 0.0,
        seconds=sum(r.seconds for r in results) / total if total else 0.0,
        cost_usd=sum(costs) if costs else None,
    )


Answerer = Callable[["Analysis", Question], Awaitable[Reply]]


def agent_answerer(llm: LLM, *, max_steps: int = 8, tool_calls: ToolCalls = "auto") -> Answerer:
    """The tool-using agent, on one analysed tender."""
    from zelles.agent.loop import Agent  # noqa: PLC0415
    from zelles.agent.tools import ToolContext, ToolError  # noqa: PLC0415

    async def answer(analysis: Analysis, question: Question) -> Reply:
        async def load(document_id: str) -> Analysis:
            if document_id != analysis.document_id:
                raise ToolError(f"no document {document_id!r}; use {analysis.document_id!r}")
            return analysis

        async def listing() -> list[dict[str, Any]]:
            return [{"id": analysis.document_id, "filename": analysis.document.filename}]

        started = time.perf_counter()
        agent = Agent(llm, ToolContext(load, listing), max_steps=max_steps, tool_calls=tool_calls)
        result = await agent.run(question.question, document_id=analysis.document_id)
        return Reply(
            short=result.short,
            text=result.answer,
            cited=list(
                dict.fromkeys(
                    [*result.passages, *cited_passages(f"{result.short} {result.answer}")]
                )
            ),
            tool_calls=sum(1 for s in result.steps if s.action != "final_answer"),
            seconds=time.perf_counter() - started,
            cost_usd=result.usage.cost_usd,
            stopped=result.stopped,
            tool_calls_mode=result.tool_calls,
        )

    return answer


def qa_answerer(llm: LLM, *, k: int = 6) -> Answerer:
    """The one-shot cited Q&A: retrieve passages, answer once."""
    from zelles.qa import answer_question  # noqa: PLC0415

    async def answer(analysis: Analysis, question: Question) -> Reply:
        started = time.perf_counter()
        try:
            out = await answer_question(question.question, analysis.index, llm, k=k)
        except LLMError as exc:
            return Reply(
                text=f"error: {exc}", seconds=time.perf_counter() - started, stopped="error"
            )
        short = out.short or ("" if out.found else "non précisé")
        cited = [c.chunk_id for c in out.citations] + cited_passages(out.answer)
        return Reply(
            short=short,
            text=out.answer,
            cited=list(dict.fromkeys(cited)),
            seconds=time.perf_counter() - started,
            cost_usd=out.usage.cost_usd,
        )

    return answer


ANSWERERS = ("agent", "qa")


def question_cases(folder: Path) -> list[tuple[str, Path, Path]]:
    """The cases of a folder that hold a tender and a questions file: (name, source, questions)."""
    cases = []
    for case_dir in sorted(p for p in folder.iterdir() if p.is_dir()):
        source = next((case_dir / n for n in SOURCE_NAMES if (case_dir / n).exists()), None)
        if source is not None and (case_dir / QUESTIONS_FILE).exists():
            cases.append((case_dir.name, source, case_dir / QUESTIONS_FILE))
    return cases


class KeyProblem(BaseModel):
    case: str
    id: str
    error: bool = Field(description="An error makes the question unscorable; a warning may not.")
    problem: str
    detail: str = ""


async def check_questions(folder: Path, settings: Settings) -> tuple[int, list[KeyProblem]]:
    """Check question keys without a model, as an annotator finishes them.

    Errors: an evidence quote the scorer cannot find in the tender as the rules
    read it. Warnings: a ``must`` term missing from the reference answer, or from
    every evidence quote (often a typo, sometimes a composed answer).
    """
    from zelles.pipeline import analyze  # noqa: PLC0415

    checked, problems = 0, []
    for case, source, questions_file in question_cases(folder):
        analysis = await analyze(
            source.read_bytes(),
            source.name,
            settings=settings,
            summarize=False,
        )
        for question in load_questions(questions_file):
            checked += 1
            for quote in question.evidence:
                if not any(locate_quote(quote, c.text) >= FUZZY_THRESHOLD for c in analysis.chunks):
                    problems.append(
                        KeyProblem(
                            case=case,
                            id=question.id,
                            error=True,
                            problem="evidence not in the tender",
                            detail=quote,
                        )
                    )
            answer, quoted = fold_terms(question.answer), fold_terms(" ".join(question.evidence))
            for term in question.must:
                options = [term] if isinstance(term, str) else term
                wanted = " | ".join(options)
                if question.answer and not any(fold_terms(o) in answer for o in options):
                    problems.append(
                        KeyProblem(
                            case=case,
                            id=question.id,
                            error=False,
                            problem="must term not in the answer",
                            detail=wanted,
                        )
                    )
                if question.evidence and not any(fold_terms(o) in quoted for o in options):
                    problems.append(
                        KeyProblem(
                            case=case,
                            id=question.id,
                            error=False,
                            problem="must term in no evidence quote",
                            detail=wanted,
                        )
                    )
    return checked, problems


async def run_questions(
    folder: Path,
    settings: Settings,
    *,
    answerer: str = "agent",
    max_steps: int = 8,
    tool_calls: ToolCalls = "auto",
    llm: LLM | None = None,
) -> QuestionReport:
    """Ask every case's questions: the rules read the tender, the model only answers.

    ``llm`` overrides the settings' model (tests pass a scripted one).
    """
    from zelles.pipeline import analyze  # noqa: PLC0415

    if answerer not in ANSWERERS:
        raise ValueError(f"answerer must be one of {', '.join(ANSWERERS)}")
    llm = llm or create_llm(settings.llm_model, settings)
    if llm is None:
        raise ValueError("answering questions needs a model, e.g. --model ollama:qwen3:8b")
    embedder = create_embedder(settings.embedding_model, settings)
    answer = (
        agent_answerer(llm, max_steps=max_steps, tool_calls=tool_calls)
        if answerer == "agent"
        else qa_answerer(llm, k=settings.retrieval_top_k)
    )
    started = datetime.now(UTC)
    files: list[Path] = []
    results: list[QuestionResult] = []
    modes: set[str] = set()
    try:
        for case, source, questions_file in question_cases(folder):
            files.append(questions_file)
            questions = load_questions(questions_file)
            analysis = await analyze(
                source.read_bytes(),
                source.name,
                settings=settings,
                embedder=embedder,
                summarize=False,
            )
            for question in questions:
                reply = await answer(analysis, question)
                modes.add(reply.tool_calls_mode)
                results.append(score_reply(case, question, reply, analysis.chunks))
    finally:
        await llm.aclose()
        if embedder is not None:
            await embedder.aclose()
    manifest = QuestionManifest(
        git_commit=git_commit(),
        questions_sha256=keys_digest(files),
        cases=len(files),
        questions=len(results),
        model=llm.name,
        answerer=answerer,
        tool_calls=", ".join(sorted(m for m in modes if m)) or None,
        embedding_model=settings.embedding_model,
        started_at=started,
    )
    return summarize(results, manifest)
