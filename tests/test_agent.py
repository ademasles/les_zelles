from typing import Any

import pytest

from zeal.agent.loop import (
    ANSWER_WITH_TOOL,
    CONCLUDE_SYSTEM,
    LAST_STEP,
    NOT_STATED,
    OUT_OF_STEPS,
    REPEATING,
    UNSUPPORTED,
    Agent,
    _call_key,
)
from zeal.agent.tools import ToolContext, ToolError, ToolRegistry
from zeal.config import Settings
from zeal.domain.spec import FIELD_CATALOG
from zeal.llm.base import (
    AssistantTurn,
    LLMError,
    Message,
    ToolCall,
    ToolResult,
    ToolSpec,
    Turn,
)
from zeal.llm.fake import FakeLLM, FakeToolLLM
from zeal.pipeline import Analysis, analyze


async def _ctx(sample_bytes: bytes, settings: Settings) -> tuple[ToolContext, Analysis]:
    analysis = await analyze(sample_bytes, "cctp.md", settings=settings)

    async def load(document_id: str) -> Analysis:
        assert document_id == analysis.document_id
        return analysis

    async def list_docs() -> list[dict[str, Any]]:
        return [{"id": analysis.document_id, "filename": "cctp.md"}]

    return ToolContext(load=load, list_documents=list_docs), analysis


async def test_tools_registry(sample_bytes: bytes, settings: Settings) -> None:
    ctx, analysis = await _ctx(sample_bytes, settings)
    registry = ToolRegistry()
    doc = analysis.document_id
    reqs = await registry.call(ctx, "get_requirements", {"document_id": doc, "field": "aev"})
    assert {r["value"] for r in reqs} == {"A*3 E*7B V*A2", "A*4 E*9A V*C3"}
    assert all(r["passage"] == r["citation"]["chunk_id"] for r in reqs)
    hits = await registry.call(
        ctx, "search_passages", {"document_id": doc, "query": "entrées d'air hygroréglables"}
    )
    assert hits[0]["locator"].endswith("4.2 Entrées d'air")
    nodes = await registry.call(
        ctx, "graph_find", {"document_id": doc, "text": "36.5", "node_type": "Standard"}
    )
    neighbors = await registry.call(
        ctx, "graph_neighbors", {"document_id": doc, "node_id": nodes[0]["id"]}
    )
    assert any(n["relation"] == "GOVERNS" for n in neighbors)
    assert len(registry.openai_tools()) == len(registry.anthropic_tools()) == 10
    assert [s.name for s in registry.specs()] == list(registry.tools)

    async def missing(document_id: str) -> Analysis:
        raise KeyError(document_id)

    with pytest.raises(ToolError, match="not found"):  # told to the model, not raised
        await registry.call(
            ToolContext(missing, ctx.list_documents), "outline", {"document_id": "x"}
        )


async def test_agent_loop(sample_bytes: bytes, settings: Settings) -> None:
    ctx, analysis = await _ctx(sample_bytes, settings)
    script = iter(
        [
            {
                "thought": "Look up the thermal requirement",
                "action": "get_requirements",
                "arguments": {"document_id": analysis.document_id, "field": "uw"},
            },
            {"thought": "Bad call to test errors", "action": "no_such_tool", "arguments": {}},
            {
                "thought": "Done",
                "action": "final_answer",
                "arguments": {},
                "answer": "Uw ≤ 1,3 W/m².K for the PVC windows [c0005] and ≤ 1,6 for the hall [c0008].",
            },
        ]
    )

    def responder(system: str, messages: list[Message], schema: type[Any] | None) -> Any:
        if len(messages) > 1:
            assert messages[-1].content.startswith(("Observation", "Tool error"))
        return next(script)

    result = await Agent(FakeLLM(responder), ctx).run("Quel Uw ?", document_id=analysis.document_id)
    assert result.stopped == "answer"
    assert "1,3" in result.answer
    assert result.passages == ["c0005", "c0008"]
    assert [s.action for s in result.steps] == ["get_requirements", "no_such_tool", "final_answer"]
    assert result.steps[0].observation and "1.3" in result.steps[0].observation
    assert result.steps[1].error


async def test_native_agent_loop(sample_bytes: bytes, settings: Settings) -> None:
    ctx, analysis = await _ctx(sample_bytes, settings)
    doc = analysis.document_id
    reqs = analysis.sheet.requirements
    i, uw_req = next((i, r) for i, r in enumerate(reqs) if r.field == "uw" and r.citation)
    assert uw_req.citation is not None
    uw = ToolCall("a", "get_requirements", {"document_id": doc, "field": "uw"})
    script = iter(
        [
            AssistantTurn(
                "Je cherche le Uw.",
                (
                    uw,
                    ToolCall("b", "no_such_tool", {}),
                    ToolCall("c", "search_passages", {}, error="arguments are not valid JSON"),
                ),
            ),
            AssistantTurn("", (ToolCall("d", "final_answer", {"short": "1,3"}),)),
            AssistantTurn(
                "",
                (
                    ToolCall(
                        "e",
                        "final_answer",
                        {
                            "short": "1,3 W/m².K",
                            "answer": "Uw ≤ 1,3 W/m².K [c0005].",
                            "passages": [f"req:{i}", "chunk:c0005"],
                        },
                    ),
                ),
            ),
        ]
    )
    seen: list[list[Turn]] = []

    def respond(system: str, turns: list[Turn], tools: list[ToolSpec]) -> AssistantTurn:
        assert "final_answer" in system and tools[-1].name == "final_answer"
        assert len(tools) == 11
        seen.append(turns)
        return next(script)

    result = await Agent(FakeToolLLM(respond), ctx).run("Quel Uw ?", document_id=doc)
    assert (result.stopped, result.tool_calls, result.short) == ("answer", "native", "1,3 W/m².K")
    assert "[c0005]" in result.answer
    # a requirement named stands for its passage; ids come once each
    assert result.passages == list(dict.fromkeys([uw_req.citation.chunk_id, "c0005"]))
    assert [s.action for s in result.steps] == [
        "get_requirements",
        "no_such_tool",
        "search_passages",
        "final_answer",
        "final_answer",
    ]
    assert result.steps[0].observation and "1.3" in result.steps[0].observation
    assert all(s.error for s in result.steps[1:4])
    told = [t for t in seen[1] if isinstance(t, ToolResult)]
    assert [t.call.id for t in told] == ["a", "b", "c"]
    assert told[1].content.startswith("Tool error") and told[2].content.startswith("Tool error")
    assert isinstance(seen[2][-1], ToolResult) and "answer" in seen[2][-1].content
    assert result.usage.calls == 3


async def test_native_plain_reply_and_step_limit(sample_bytes: bytes, settings: Settings) -> None:
    ctx, analysis = await _ctx(sample_bytes, settings)

    asked: list[list[str]] = []

    def plain(system: str, turns: list[Turn], tools: list[ToolSpec]) -> AssistantTurn:
        asked.append([t.name for t in tools])
        if len(asked) == 2:  # prose gets one request to answer with the tool
            assert turns[-1] == Message("user", ANSWER_WITH_TOOL)
        return AssistantTurn("Oui, motorisés [c0011].")

    result = await Agent(FakeToolLLM(plain), ctx).run("Volets motorisés ?")
    assert result.passages == ["c0011"] and asked[1] == ["final_answer"] and len(asked) == 2
    assert (result.answer, result.short, result.stopped) == (
        "Oui, motorisés [c0011].",
        "",
        "answer",
    )

    offered: list[list[str]] = []

    def forever(system: str, turns: list[Turn], tools: list[ToolSpec]) -> AssistantTurn:
        offered.append([t.name for t in tools])
        if len(offered) == 3:  # the last step offers final_answer alone, and says so
            assert turns[-1] == Message("user", LAST_STEP)
        search = {"document_id": analysis.document_id, "query": f"volets {len(offered)}"}
        return AssistantTurn("", (ToolCall(f"c{len(turns)}", "search_passages", search),))

    def conclude(system: str, messages: list[Message], schema: type[Any] | None) -> Any:
        assert system == CONCLUDE_SYSTEM and schema is not None
        assert messages[0].content.count("search_passages {") == 3  # what each step found
        # a small model may word "not stated" as a sentence: the flag decides the short answer
        return {"stated": False, "short": "Le CCTP ne le précise pas.", "answer": "Rien."}

    result = await Agent(FakeToolLLM(forever, conclude), ctx, max_steps=3).run("?")
    assert len(offered[0]) == 11 and offered[2] == ["final_answer"]
    assert (result.stopped, result.short, result.answer) == ("max_steps", NOT_STATED, "Rien.")
    assert [s.action for s in result.steps] == ["search_passages"] * 3 + ["final_answer"]
    assert result.usage.calls == 4


async def test_a_repeated_call_is_not_run_again(sample_bytes: bytes, settings: Settings) -> None:
    ctx, analysis = await _ctx(sample_bytes, settings)
    doc = analysis.document_id
    uw = {"document_id": doc, "field": "uw"}
    offered: list[list[str]] = []

    def native(system: str, turns: list[Turn], tools: list[ToolSpec]) -> AssistantTurn:
        offered.append([t.name for t in tools])
        if len(tools) == 1:  # two repeats: only the final answer is left
            assert turns[-1] == Message("user", REPEATING)
            final = {"short": "non précisé", "answer": "Le CCTP ne le dit pas."}
            return AssistantTurn("", (ToolCall("f", "final_answer", final),))
        # the same call, its arguments in another order and case, is a repeat
        again = {"field": "uw", "document_id": doc} if len(offered) % 2 else uw
        return AssistantTurn("", (ToolCall(f"r{len(turns)}", "get_requirements", again),))

    result = await Agent(FakeToolLLM(native), ctx).run("Quel Uw ?", document_id=doc)
    assert (result.stopped, result.short) == ("answer", "non précisé")
    assert [s.error for s in result.steps] == [None, "repeated call", "repeated call", None]
    assert result.steps[0].observation and result.steps[1].observation is None
    assert len(offered) == 4 and offered[3] == ["final_answer"]

    seen: list[str] = []

    def json_action(system: str, messages: list[Message], schema: type[Any] | None) -> Any:
        seen.append(messages[-1].content)
        if messages[-1].content.endswith(REPEATING):
            return {"action": "final_answer", "short": "non précisé", "answer": "Rien."}
        return {"action": "search_passages", "arguments": {"document_id": doc, "query": " Uw "}}

    result = await Agent(FakeLLM(json_action), ctx).run("Quel Uw ?", document_id=doc)
    assert (result.stopped, len(result.steps)) == ("answer", 4)
    assert seen[2].startswith("Tool error: You already called search_passages")
    assert [s.error for s in result.steps[:3]] == [None, "repeated call", "repeated call"]


def test_a_call_is_told_apart_by_its_tool_and_arguments() -> None:
    key = _call_key("search_passages", {"query": "Volets  roulants", "k": 5, "lot": None})
    assert key == _call_key("search_passages", {"k": 5, "query": "volets roulants"})
    assert key != _call_key("search_passages", {"k": 8, "query": "volets roulants"})
    assert key != _call_key("read_passage", {"k": 5, "query": "volets roulants"})


async def test_out_of_steps_answers_from_the_results(
    sample_bytes: bytes, settings: Settings
) -> None:
    ctx, analysis = await _ctx(sample_bytes, settings)
    search = {"document_id": analysis.document_id, "query": "délai d'exécution"}

    def json_action(system: str, messages: list[Message], schema: type[Any] | None) -> Any:
        if system == CONCLUDE_SYSTEM:  # the steps ran out: one request without tools
            assert "TOOL RESULTS" in messages[0].content and len(messages) == 1
            return {"stated": True, "short": " 8 semaines", "answer": "8 semaines [c0003]."}
        return {"action": "search_passages", "arguments": search}

    result = await Agent(FakeLLM(json_action), ctx, max_steps=2).run("Quel délai ?")
    assert (result.stopped, result.short, result.passages) == ("max_steps", "8 semaines", ["c0003"])
    assert (result.tool_calls, len(result.steps)) == ("json", 3)

    def refuse(system: str, messages: list[Message], schema: type[Any] | None) -> Any:
        if system == CONCLUDE_SYSTEM:
            raise LLMError("fake: no valid JSON")
        return {"action": "search_passages", "arguments": search}

    result = await Agent(FakeLLM(refuse), ctx, max_steps=2).run("Quel délai ?")
    assert (result.stopped, result.short, result.answer) == ("max_steps", "", OUT_OF_STEPS)
    assert len(result.steps) == 2


async def test_last_step_asks_for_the_answer(sample_bytes: bytes, settings: Settings) -> None:
    ctx, analysis = await _ctx(sample_bytes, settings)
    search = {"document_id": analysis.document_id, "query": "délai d'exécution"}

    def native(system: str, turns: list[Turn], tools: list[ToolSpec]) -> AssistantTurn:
        if len(tools) > 1:
            return AssistantTurn("", (ToolCall(f"s{len(turns)}", "search_passages", search),))
        final = {"short": "non précisé", "answer": "Le CCTP ne le dit pas."}
        return AssistantTurn("", (ToolCall("f", "final_answer", final),))

    result = await Agent(FakeToolLLM(native), ctx, max_steps=3).run("Quel délai ?")
    assert (result.stopped, result.short, len(result.steps)) == ("answer", "non précisé", 3)

    def json_action(system: str, messages: list[Message], schema: type[Any] | None) -> Any:
        if not messages[-1].content.endswith(LAST_STEP):
            return {"action": "search_passages", "arguments": search}
        return {"action": "final_answer", "short": "non précisé", "answer": "Rien."}

    result = await Agent(FakeLLM(json_action), ctx, max_steps=2).run("Quel délai ?")
    assert (result.stopped, result.short, len(result.steps)) == ("answer", "non précisé", 2)


async def test_refused_tools_fall_back_to_json(sample_bytes: bytes, settings: Settings) -> None:
    ctx, _ = await _ctx(sample_bytes, settings)
    refusals = 0

    def refuse(system: str, turns: list[Turn], tools: list[ToolSpec]) -> AssistantTurn:
        nonlocal refusals
        refusals += 1
        raise LLMError("fake:no-tools: HTTP 400: model does not support tools")

    def json_action(system: str, messages: list[Message], schema: type[Any] | None) -> Any:
        return {
            "action": "final_answer",
            "short": "non précisé",
            "answer": "Le CCTP n'en dit rien.",
        }

    llm = FakeToolLLM(refuse, json_action, name="fake:no-tools")
    try:
        with pytest.raises(ValueError, match="no native tool calls"):
            Agent(FakeLLM(json_action), ctx, tool_calls="native")
        failed = await Agent(llm, ctx, tool_calls="native").run("Délai ?")
        assert (failed.stopped, failed.tool_calls) == ("error", "native")
        for _ in range(2):  # the refusal is remembered: one failed call, not one a question
            result = await Agent(llm, ctx).run("Délai ?")
            assert (result.tool_calls, result.short) == ("json", "non précisé")
        assert refusals == 2
    finally:
        Agent.refused_tools.discard("fake:no-tools")


async def test_other_errors_stop_the_native_agent(sample_bytes: bytes, settings: Settings) -> None:
    ctx, _ = await _ctx(sample_bytes, settings)

    def broken(system: str, turns: list[Turn], tools: list[ToolSpec]) -> AssistantTurn:
        raise LLMError("fake:tools: cannot reach http://localhost:8080/v1")

    result = await Agent(FakeToolLLM(broken), ctx).run("?")
    assert (result.stopped, result.tool_calls) == ("error", "native")
    assert "fake:tools" not in Agent.refused_tools


@pytest.mark.parametrize(
    "written",
    [
        'final_answer {"short": "oui", "answer": "Oui [c0010].", "passages": ["c0010"]}',
        '<tool_call>{"name": "final_answer", "arguments": {"short": "oui", "answer": "Oui."}}'
        "</tool_call>",
    ],
)
async def test_final_answer_written_as_text(
    written: str, sample_bytes: bytes, settings: Settings
) -> None:
    ctx, _ = await _ctx(sample_bytes, settings)

    def respond(system: str, turns: list[Turn], tools: list[ToolSpec]) -> AssistantTurn:
        return AssistantTurn(written)

    result = await Agent(FakeToolLLM(respond), ctx).run("Volets motorisés ?")
    # nothing was read, so the answer is asked back once, then taken as it is
    assert (result.short, result.stopped, result.usage.calls) == ("oui", "answer", 2)
    assert result.answer.startswith("Oui")


async def test_prose_then_final_answer(sample_bytes: bytes, settings: Settings) -> None:
    ctx, _ = await _ctx(sample_bytes, settings)

    def respond(system: str, turns: list[Turn], tools: list[ToolSpec]) -> AssistantTurn:
        if len(tools) > 1:
            return AssistantTurn("Les volets roulants sont motorisés.")
        final = {"short": "oui", "answer": "Oui [c0010].", "passages": ["c0010"]}
        return AssistantTurn("", (ToolCall("f", "final_answer", final),))

    result = await Agent(FakeToolLLM(respond), ctx).run("Volets motorisés ?")
    assert (result.short, result.passages, result.usage.calls) == ("oui", ["c0010"], 3)


async def test_an_answer_must_cite_a_passage_it_was_shown(
    sample_bytes: bytes, settings: Settings
) -> None:
    ctx, analysis = await _ctx(sample_bytes, settings)
    doc = analysis.document_id
    uw = ToolCall("u", "get_requirements", {"document_id": doc, "field": "uw"})
    shown = next(
        r.citation.chunk_id
        for r in analysis.sheet.requirements
        if r.field == "uw" and r.citation and r.citation.chunk_id
    )
    told: list[str] = []

    def native(system: str, turns: list[Turn], tools: list[ToolSpec]) -> AssistantTurn:
        if len(turns) == 1:
            return AssistantTurn("", (uw,))
        if isinstance(turns[-1], ToolResult) and turns[-1].call.name == "final_answer":
            told.append(turns[-1].content)
            final = {"short": "Non précisé.", "answer": "Le CCTP ne le dit pas."}
        else:  # an answer that cites a passage it never saw
            final = {"short": "oui", "answer": "Oui [c9999].", "passages": ["c9999"]}
        return AssistantTurn("", (ToolCall(f"f{len(turns)}", "final_answer", final),))

    result = await Agent(FakeToolLLM(native), ctx).run("Volets motorisés ?", document_id=doc)
    assert (result.short, result.usage.calls) == ("Non précisé.", 3)
    assert told == [f"Tool error: {UNSUPPORTED}"]
    assert [s.error for s in result.steps] == [None, "no passage shown", None]

    def cites(system: str, turns: list[Turn], tools: list[ToolSpec]) -> AssistantTurn:
        if len(turns) == 1:
            return AssistantTurn("", (uw,))
        final = {"short": "1,3", "answer": f"Uw 1,3 [{shown}].", "passages": [shown]}
        return AssistantTurn("", (ToolCall("f", "final_answer", final),))

    result = await Agent(FakeToolLLM(cites), ctx).run("Quel Uw ?", document_id=doc)
    assert (result.short, result.usage.calls) == ("1,3", 2)

    def json_action(system: str, messages: list[Message], schema: type[Any] | None) -> Any:
        if messages[-1].content.endswith(UNSUPPORTED):
            return {"action": "final_answer", "short": "non précisé", "answer": "Rien."}
        return {"action": "final_answer", "short": "oui", "answer": "Oui."}

    result = await Agent(FakeLLM(json_action), ctx).run("Volets motorisés ?")
    assert (result.short, result.usage.calls) == ("non précisé", 2)


def test_requirements_tool_tells_what_each_field_holds() -> None:
    spec = next(s for s in ToolRegistry().specs() if s.name == "get_requirements")
    assert all(field.value in spec.description for field in FIELD_CATALOG)
    for note in ("shutters = roller shutters and every other sun protection", "CE marking"):
        assert note in spec.description
