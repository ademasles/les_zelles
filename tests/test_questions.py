import json
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from zelles.cli import app
from zelles.config import Settings
from zelles.evaluation.questions import (
    QUESTIONS_FILE,
    Question,
    Reply,
    check_questions,
    cited_passages,
    load_questions,
    missing_terms,
    run_questions,
    score_reply,
    verdict,
    wilson,
)
from zelles.extraction.verify import FUZZY_THRESHOLD, locate_quote
from zelles.llm.base import AssistantTurn, Message, ToolCall, ToolSpec, Turn
from zelles.llm.fake import FakeLLM, FakeToolLLM
from zelles.pipeline import Analysis, analyze

GOLDEN = Path(__file__).resolve().parent.parent / "evals" / "golden"
SAMPLE_QUESTIONS = GOLDEN / "residence_tilleuls" / QUESTIONS_FILE


@pytest.mark.parametrize(
    ("short", "kind"),
    [
        ("Oui", "yes"),
        ("oui, manœuvre électrique", "yes"),
        ("Yes.", "yes"),
        ("Non", "no"),
        ("No", "no"),
        ("Non précisé", "absent"),
        ("non indiqué dans le CCTP", "absent"),
        ("Not stated", "absent"),
        ("", "absent"),
        ("Uw ≤ 1,3 W/m².K", "value"),
        ("Nonante", "value"),
    ],
)
def test_verdict_reads_the_short_answer(short: str, kind: str) -> None:
    assert verdict(short) == kind


@pytest.mark.parametrize(
    ("must", "said", "right"),
    [
        (["A4", "E7B", "VA2"], "A*4 E*7B V*A2", True),
        (["A*4", "E*9A", "V*C3"], "classes A4, E9A et VC3", True),
        (["A*4"], "A * 4", True),
        (["A*4"], "A*3 E*7B V*A4", False),
        (["E*7B"], "E*7A", False),
    ],
)
def test_must_terms_ignore_the_star_of_an_aev_class(
    must: list[str], said: str, right: bool
) -> None:
    question = Question(id="q", question="AEV ?", kind="value", must=must, evidence=["AEV"])
    assert (missing_terms(question, Reply(short=said)) == []) is right


def test_cited_passages_keep_order_and_drop_repeats() -> None:
    text = "Voir [c0005] et [c0012], déjà cité en [c0005]; pas c12 ni xc0001."
    assert cited_passages(text) == ["c0005", "c0012"]


def test_wilson_interval() -> None:
    lo, hi = wilson(45, 50)
    assert 0.78 < lo < 0.80 and 0.95 < hi < 0.97
    assert wilson(0, 0) == (0.0, 0.0)


def test_question_needs_terms_and_evidence() -> None:
    with pytest.raises(ValueError, match="must"):
        Question(id="x", question="?", kind="value", evidence=["a"])
    with pytest.raises(ValueError, match="evidence"):
        Question(id="x", question="?", kind="yes")
    Question(id="x", question="?", kind="absent")


async def test_golden_question_keys_check_clean(settings: Settings) -> None:
    checked, problems = await check_questions(GOLDEN, settings)
    assert checked == len(load_questions(SAMPLE_QUESTIONS))
    assert problems == []


BAD_KEY = {
    "id": "q1",
    "question": "Quel Uw ?",
    "kind": "value",
    "answer": "Uw ≤ 1,4",
    "must": ["1,3"],
    "evidence": ["Uw ≤ 1,3 W/m².K", "une phrase que le CCTP ne contient pas"],
}


async def test_check_finds_bad_keys(settings: Settings, tmp_path: Path) -> None:
    _case(tmp_path, [BAD_KEY])
    checked, problems = await check_questions(tmp_path / "corpus", settings)
    assert checked == 1
    assert [(p.error, p.problem) for p in problems] == [
        (True, "evidence not in the tender"),
        (False, "must term not in the answer"),
    ]


def test_cli_checks_keys_without_a_model(tmp_path: Path) -> None:
    _case(tmp_path, [BAD_KEY])
    result = CliRunner().invoke(app, ["eval-questions", str(tmp_path / "corpus"), "--check"])
    assert result.exit_code == 1
    assert (
        "evidence not in the tender" in result.output and "1 errors · 1 warnings" in result.output
    )
    blind = ["eval-questions", str(tmp_path / "corpus"), "--check", "--blind"]
    result = CliRunner().invoke(app, blind)
    assert "ne contient pas" not in result.output and "1 errors" in result.output


async def test_score_reply_right_cited_and_reasons(settings: Settings) -> None:
    analysis = await analyze(_sample(), "cctp.md", settings=settings, summarize=False)
    by_id = {q.id: q for q in load_questions(SAMPLE_QUESTIONS)}
    uw, absent, motor = by_id["q01"], by_id["q11"], by_id["q04"]
    holder = _holder(analysis, uw.evidence[0])
    other = next(c.id for c in analysis.chunks if c.id != holder)

    def score(question: Question, **reply: Any) -> tuple[bool, bool, str, str]:
        r = score_reply("case", question, Reply(**reply), analysis.chunks)
        return r.right, r.passed, r.reason, r.detail

    assert score(uw, short="1,3 W/m².K", cited=[holder]) == (True, True, "", "")
    assert score(uw, short="Uw ≤ 1.3", cited=[other]) == (True, False, "uncited", "")
    assert score(uw, short="1,3", cited=[holder, "c9999"]) == (
        True,
        False,
        "unknown_passage",
        "c9999",
    )
    assert score(uw, short="1,6 W/m².K", cited=[holder]) == (False, False, "missing", "1,3")
    assert score(uw, short="Non précisé") == (False, False, "said", "absent")
    assert score(uw, text="Le CCTP impose Uw ≤ 1,3 [c0003].", cited=[holder])[:2] == (True, True)
    assert score(absent, short="Non précisé") == (True, True, "", "")
    assert score(absent, short="Oui", cited=[holder]) == (False, False, "said", "yes")
    assert score(motor, short="Non", cited=[holder]) == (False, False, "said", "no")
    stopped = score(uw, text="I could not finish.", stopped="max_steps")
    assert stopped == (False, False, "stopped", "max_steps")


async def test_run_questions_with_the_agent_and_blind_report(settings: Settings) -> None:
    analysis = await analyze(_sample(), "cctp.md", settings=settings, summarize=False)
    questions = {q.question: q for q in load_questions(SAMPLE_QUESTIONS)}

    def oracle(system: str, messages: list[Message], schema: type[Any] | None) -> Any:
        """Answers like a perfect agent: the reference verdict, citing the evidence."""
        asked = messages[0].content.split("\n\n", 1)[1]
        question = questions[asked]
        if question.kind == "absent":
            return {"action": "final_answer", "short": "non précisé", "answer": "Rien."}
        holder = _holder(analysis, question.evidence[0])
        short = {"yes": "oui", "no": "non"}.get(question.kind, question.answer)
        if question.id == "q03":  # one wrong answer, to see it reported
            short = "A*3 E*7B V*A2"
        return {"action": "final_answer", "short": short, "answer": f"Voir [{holder}]."}

    report = await run_questions(GOLDEN, settings, llm=FakeLLM(oracle))
    assert report.total == len(questions) and report.manifest.cases == 1
    assert report.manifest.tool_calls == "json"
    assert report.passed == report.total - 1
    failed = next(r for r in report.results if not r.passed)
    assert (failed.id, failed.reason, failed.detail) == ("q03", "missing", "A*4 E*9A V*C3")
    assert report.kinds["absent"].passed == 2
    blind = report.blinded()
    assert {r.case for r in blind.results} == {"case 1"}
    assert all(not (r.question or r.answer or r.detail or r.passages) for r in blind.results)
    assert next(r for r in blind.results if not r.passed).reason == "missing"


async def test_run_questions_with_native_tool_calls(settings: Settings) -> None:
    analysis = await analyze(_sample(), "cctp.md", settings=settings, summarize=False)
    questions = {q.question: q for q in load_questions(SAMPLE_QUESTIONS)}

    def oracle(system: str, turns: list[Turn], tools: list[ToolSpec]) -> AssistantTurn:
        """Looks the evidence up once, then answers with final_answer."""
        opening = turns[0]
        assert isinstance(opening, Message)
        question = questions[opening.content.split("\n\n", 1)[1]]
        if len(turns) == 1:
            search = {"document_id": analysis.document_id, "query": question.question}
            return AssistantTurn("", (ToolCall("s", "search_passages", search),))
        if question.kind == "absent":
            final = {"short": "non précisé", "answer": "Rien."}
        else:
            short = {"yes": "oui", "no": "non"}.get(question.kind, question.answer)
            holder = _holder(analysis, question.evidence[0])
            final = {"short": short, "answer": "Voir le passage.", "passages": [holder]}
        return AssistantTurn("", (ToolCall("f", "final_answer", final),))

    report = await run_questions(
        GOLDEN, settings, tool_calls="native", llm=FakeToolLLM(oracle, name="fake:native")
    )
    assert (report.passed, report.total) == (len(questions), len(questions))
    assert report.manifest.tool_calls == "native" and report.tool_calls == 1.0


async def test_run_questions_with_the_one_shot_qa(settings: Settings, tmp_path: Path) -> None:
    _case(
        tmp_path,
        [
            {
                "id": "q1",
                "question": "Quel Uw pour les fenêtres ?",
                "kind": "value",
                "must": ["1,3"],
                "evidence": ["Uw ≤ 1,3 W/m².K"],
            },
            {"id": "q2", "question": "Quel délai ?", "kind": "absent"},
        ],
    )

    def responder(system: str, messages: list[Message], schema: type[Any] | None) -> Any:
        prompt = messages[-1].content
        if "délai" in prompt:
            return {"found": False, "answer": "Les passages ne le disent pas."}
        passages = prompt.split("PASSAGES\n\n", 1)[1].split("\n\nQUESTION", 1)[0]
        passage = next(p[1:6] for p in passages.split("\n\n---\n\n") if "1,3 W" in p)
        return {
            "found": True,
            "short": "1,3 W/m².K",
            "answer": "Uw ≤ 1,3 W/m².K.",
            "citations": [{"chunk_id": passage, "quote": "Uw ≤ 1,3 W/m².K"}],
        }

    report = await run_questions(
        tmp_path / "corpus", settings, answerer="qa", llm=FakeLLM(responder)
    )
    assert (report.passed, report.total) == (2, 2), report.results
    assert report.manifest.tool_calls is None


def test_cli_refuses_without_a_model() -> None:
    result = CliRunner().invoke(app, ["eval-questions", str(GOLDEN), "--model", "none"])
    assert result.exit_code == 2
    assert "needs a model" in result.output
    result = CliRunner().invoke(app, ["eval-questions", str(GOLDEN), "--tool-calls", "xml"])
    assert result.exit_code == 2
    assert "one of auto, native, json" in result.output


def _case(root: Path, questions: list[dict[str, Any]]) -> None:
    case = root / "corpus" / "tender"
    case.mkdir(parents=True)
    (case / "cctp.md").write_bytes(_sample())
    (case / QUESTIONS_FILE).write_text(json.dumps({"questions": questions}), encoding="utf-8")


def _sample() -> bytes:
    return (GOLDEN / "residence_tilleuls" / "cctp.md").read_bytes()


def _holder(analysis: Analysis, quote: str) -> str:
    return next(
        (c.id for c in analysis.chunks if locate_quote(quote, c.text) >= FUZZY_THRESHOLD), ""
    )
