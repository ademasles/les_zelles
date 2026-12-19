"""A small, provider-agnostic agent loop over the tool registry.

Two ways to call tools. With native function calling, the model receives the
tools' JSON schemas through the API and asks for tools itself; it answers by
calling ``final_answer``. Local servers offer it for most recent models (Ollama,
llama.cpp with its Jinja templates, vLLM), as do the cloud APIs. Otherwise each
step the model returns one JSON action, validated with Pydantic: call a tool,
or give the final answer. That works with any model that can produce JSON.
``tool_calls="auto"`` uses native calls where the client has them and falls
back to JSON actions when the server or the model refuses tools. The full trace
(actions, observations, tokens) is returned for debugging and evaluation.
"""

from __future__ import annotations

import json
import logging
import re
import time
import unicodedata
from typing import Any, ClassVar, Literal

from pydantic import BaseModel, Field, ValidationError

from zeal.agent.tools import ToolContext, ToolError, ToolRegistry
from zeal.domain.spec import Usage
from zeal.llm.base import (
    LLM,
    AssistantTurn,
    LLMError,
    Message,
    ToolCall,
    ToolCaller,
    ToolResult,
    ToolSpec,
    Turn,
)
from zeal.llm.openai_compat import extract_json

log = logging.getLogger(__name__)

ToolCalls = Literal["auto", "native", "json"]
TOOL_CALLS: tuple[ToolCalls, ...] = ("auto", "native", "json")

_RULES = """\
Rules:
- Ground every claim in tool results. With final_answer, list in `passages` the ids of \
the passages that state the answer (a search hit's `chunk_id`, a requirement's \
`passage`, like c0012), and cite them in `answer` as [c0012].
- Prefer get_requirements and the graph for structured facts, search_passages for wording.
- Answer exactly what is asked. A blind, a brise-soleil or a louvre is not a roller \
shutter. A standard (NF EN, NF DTU), CE marking or a technical approval (Avis Technique) \
is not a label. A general clause that covers a product where there is one (le cas \
échéant) does not show that this lot includes it.
- Stop as soon as you can answer. If the documents do not say, say so: when two \
searches find nothing on the subject, answer that it is not stated.
- With final_answer, `short` is the bare answer: yes or no (oui or non in French) for a \
yes-no question, otherwise the value itself; "not stated" ("non précisé") when the \
documents do not say. `answer` explains it, with the passage ids.
- Answer in the language of the question.
"""

AGENT_SYSTEM = (
    """\
You are an assistant for joinery estimators working on French tender specifications \
(CCTP). You answer by using tools that read analysed CCTPs: search passages, read \
requirements, walk the knowledge graph, check products, find conflicts.

Work step by step. At each step reply with one JSON object:
{{"thought": "<one short sentence>", "action": "<tool name or final_answer>", \
"arguments": {{...}}, "short": "<only with final_answer>", "answer": "<only with final_answer>", \
"passages": ["<only with final_answer>"]}}

"""
    + _RULES.replace("{", "{{").replace("}", "}}")
    + """
Tools:
{tools}
"""
)

NATIVE_SYSTEM = (
    """\
You are an assistant for joinery estimators working on French tender specifications \
(CCTP). You answer by calling the tools, which read analysed CCTPs: search passages, \
read requirements, walk the knowledge graph, check products, find conflicts. When \
you can answer, call final_answer.

"""
    + _RULES
)

MAX_OBSERVATION_CHARS = 6000
LAST_STEP = (
    "This is your last step: give the final answer now, from what you found. If you "
    "found nothing on the subject, say that it is not stated (non précisé)."
)
ANSWER_WITH_TOOL = (
    "Give that answer with the final_answer tool: `short` (oui, non, the value, or non "
    "précisé), `answer`, and `passages`."
)
# An agent step writes a short action or answer; more is a model running away.
MAX_STEP_TOKENS = 2048
OUT_OF_STEPS = "I could not finish within the step limit. Partial findings are in the trace."
# When the steps run out with no answer, one last request without tools answers from
# the tool results, the latest first kept up to this size.
MAX_CONCLUDE_CHARS = 24_000
CONCLUDE_SYSTEM = """\
You assist joinery estimators working on French tender specifications (CCTP). The \
searches are over: answer the question now, from the tool results below and nothing else.
Reply with one JSON object: \
{"stated": true, "short": "...", "answer": "...", "passages": ["..."]}.
- `stated`: false when the results do not state the answer.
- `short`: when stated, the bare answer, a few words at most: oui or non for a yes-no \
question, otherwise the value itself.
- `answer`: one or two sentences, citing the passages that state it as [c0012].
- `passages`: the ids of those passages.
Answer in the language of the question.
"""
# The short answer of a question the tool results do not answer, in the tenders' language.
NOT_STATED = "non précisé"
# A stated answer must cite a passage the tools showed; one that cites none is asked
# once to give it, or to say that the documents do not state the answer.
UNSUPPORTED = (
    "Your answer cites no passage from the tool results above. Give the final answer "
    "again with the passage ids that state it. If no passage states it, the answer is "
    "that it is not stated (non précisé)."
)
_NOT_STATED_SHORT = re.compile(
    r"^\W*(?:non|pas) (?:precise|indique|mentionne|specifie|renseigne)|^\W*not "
    r"(?:stated|specified|mentioned)|^\W*absent"
)
# A call the model already made, with the same arguments, is not run again: a small
# model that does not find what it wants tends to ask the same thing until the steps
# run out. After this many repeats only the final answer is offered.
MAX_REPEATS = 2
REPEATED = (
    "You already called {name} with these arguments; its result is above and has not "
    "changed. Call another tool or ask something else, or give the final answer."
)
REPEATING = (
    "You are repeating calls that are already answered above. Give the final answer now, "
    "from what you found. If you found nothing on the subject, say that it is not stated "
    "(non précisé)."
)


_REQ = re.compile(r"\breq:(\d+)\b")
_PASSAGE = re.compile(r"\b(c\d{4})\b")


class AgentAction(BaseModel):
    thought: str = ""
    action: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    short: str | None = None
    answer: str | None = None
    passages: list[str] | None = None


class FinalAnswer(BaseModel):
    short: str = Field(
        default="",
        description="The bare answer: yes or no (oui or non), the value itself, "
        "or not stated (non précisé).",
    )
    answer: str = Field(description="The answer explained, citing passage ids like [c0012].")
    passages: list[str] = Field(
        default_factory=list,
        description="Ids of the passages that state the answer, like c0012: a search hit's "
        "chunk_id or a requirement's passage.",
    )


FINAL_ANSWER = ToolSpec(
    "final_answer", "Give the final answer to the question.", FinalAnswer.model_json_schema()
)


class _Conclusion(BaseModel):
    """The answer asked for when the steps run out: whether the results state it comes
    first, so that a small model need not word "not stated" in the short answer."""

    stated: bool = Field(description="False when the tool results do not state the answer.")
    short: str = Field(default="", description="When stated: oui, non or the value itself.")
    answer: str = Field(description="One or two sentences, citing passage ids like [c0012].")
    passages: list[str] = Field(default_factory=list)


class TraceStep(BaseModel):
    action: str
    arguments: dict[str, Any]
    thought: str = ""
    observation: str | None = None
    error: str | None = None
    seconds: float = 0.0


class AgentResult(BaseModel):
    answer: str
    short: str = Field(default="", description="The bare answer: yes, no, the value or not stated.")
    steps: list[TraceStep]
    usage: Usage
    stopped: str = Field(description="'answer', 'max_steps' or 'error'")
    tool_calls: str = Field(default="json", description="'native' or 'json'.")
    passages: list[str] = Field(
        default_factory=list,
        description="Passages the answer gives, each requirement named replaced by its passage.",
    )


class _ToolsRefusedError(Exception):
    """The server or the model does not take native tool calls."""


def _refuses_tools(exc: LLMError) -> bool:
    text = str(exc).lower()
    return "tool" in text and any(f"http {code}" in text for code in (400, 404, 422, 500, 501))


def _call_key(name: str, arguments: dict[str, Any]) -> str:
    """A call told apart from another by its tool and its arguments, whatever their
    order, case or the spaces around their words."""

    def plain(value: Any) -> Any:
        if isinstance(value, str):
            return " ".join(value.split()).casefold()
        if isinstance(value, dict):
            return {k: plain(v) for k, v in value.items() if v not in (None, "", [], {})}
        if isinstance(value, list):
            return [plain(v) for v in value]
        return value

    return f"{name} {json.dumps(plain(arguments), sort_keys=True, default=str)}"


def _states(short: str) -> bool:
    """Whether a short answer states something, rather than that the documents do not."""
    folded = unicodedata.normalize("NFKD", short.casefold())
    folded = "".join(c for c in folded if not unicodedata.combining(c)).strip()
    return bool(folded) and not _NOT_STATED_SHORT.match(folded)


def _shown(steps: list[TraceStep]) -> set[str]:
    """The passage ids the tools gave the model."""
    return {pid for s in steps for pid in _PASSAGE.findall(s.observation or "")}


def _final_in_text(text: str) -> FinalAnswer | None:
    """A final answer the model wrote out as text instead of calling the tool."""
    if "answer" not in text:
        return None
    try:
        data = extract_json(text)
    except ValueError:
        return None
    if isinstance(data, dict) and isinstance(data.get("arguments"), dict):
        data = data["arguments"]  # {"name": "final_answer", "arguments": {...}}
    try:
        return FinalAnswer.model_validate(data)
    except ValidationError:
        return None


def _final_answer(turn: AssistantTurn) -> FinalAnswer | None:
    """The first well-formed final_answer call of a turn; a bad one is told like any bad call."""
    for call in turn.calls:
        if call.name == FINAL_ANSWER.name and not call.error:
            try:
                return FinalAnswer.model_validate(call.arguments)
            except ValidationError:
                continue
    return None


class Agent:
    # Models whose server refused native tool calls, in this process: they get JSON actions
    # from then on, so a refusal costs one failed call and not one a question.
    refused_tools: ClassVar[set[str]] = set()

    def __init__(
        self,
        llm: LLM,
        ctx: ToolContext,
        registry: ToolRegistry | None = None,
        *,
        max_steps: int = 8,
        tool_calls: ToolCalls = "auto",
    ) -> None:
        if tool_calls not in TOOL_CALLS:
            raise ValueError(f"tool_calls must be one of {', '.join(TOOL_CALLS)}")
        if tool_calls == "native" and not isinstance(llm, ToolCaller):
            raise ValueError(f"{llm.name} has no native tool calls; use tool_calls='json'")
        self.llm, self.ctx = llm, ctx
        self.registry = registry or ToolRegistry()
        self.max_steps = max_steps
        self.tool_calls = tool_calls

    async def run(self, question: str, *, document_id: str | None = None) -> AgentResult:
        opening = question if document_id is None else f"Document id: {document_id}\n\n{question}"
        caller = self.llm if isinstance(self.llm, ToolCaller) else None
        if caller is None or self.tool_calls == "json":
            return await self._run_json(opening, document_id)
        if self.tool_calls == "auto" and caller.name in Agent.refused_tools:
            return await self._run_json(opening, document_id)
        try:
            return await self._run_native(caller, opening, document_id)
        except _ToolsRefusedError as exc:
            if self.tool_calls == "native":
                return AgentResult(
                    answer=f"Agent error: {exc}",
                    steps=[],
                    usage=Usage(),
                    stopped="error",
                    tool_calls="native",
                )
            log.warning("%s refused native tool calls; using JSON actions", caller.name)
            Agent.refused_tools.add(caller.name)
            return await self._run_json(opening, document_id)

    async def _run_native(
        self, llm: ToolCaller, opening: str, document_id: str | None
    ) -> AgentResult:
        tools = [*self.registry.specs(), FINAL_ANSWER]
        turns: list[Turn] = [Message("user", opening)]
        steps: list[TraceStep] = []
        usage = Usage()

        def result(
            answer: str, stopped: str, short: str = "", passages: list[str] | None = None
        ) -> AgentResult:
            return AgentResult(
                answer=answer,
                short=short,
                steps=steps,
                usage=usage,
                stopped=stopped,
                tool_calls="native",
                passages=passages or [],
            )

        asked_for_tool = False  # a reply in prose gets one request to use final_answer
        made: set[str] = set()  # the calls run so far
        repeats, cornered = 0, False
        challenged = False  # an answer that cites no passage shown is asked back once
        for n in range(self.max_steps):
            offered = tools
            if asked_for_tool:
                offered = [FINAL_ANSWER]
            elif repeats >= MAX_REPEATS:
                if not cornered:
                    turns.append(Message("user", REPEATING))
                    cornered = True
                offered = [FINAL_ANSWER]
            elif n and n == self.max_steps - 1:  # only final_answer is left to call
                turns.append(Message("user", LAST_STEP))
                offered = [FINAL_ANSWER]
            try:
                turn, used = await llm.call_tools(
                    system=NATIVE_SYSTEM, turns=turns, tools=offered, max_tokens=MAX_STEP_TOKENS
                )
            except LLMError as exc:
                if not steps and _refuses_tools(exc):
                    raise _ToolsRefusedError(str(exc)) from exc
                return result(f"Agent error: {exc}", "error")
            usage.add(used)
            turns.append(turn)
            final = _final_answer(turn) if turn.calls else _final_in_text(turn.text)
            if final is None and not turn.calls:
                if not asked_for_tool and n < self.max_steps - 1:
                    asked_for_tool = True
                    turns.append(Message("user", ANSWER_WITH_TOOL))
                    continue
                steps.append(TraceStep(action="final_answer", arguments={}))  # prose it is
                passages = await self._sources([], turn.text, steps, document_id)
                return result(turn.text, "answer", passages=passages)
            if final is not None:
                passages = await self._sources(final.passages, final.answer, steps, document_id)
                if (
                    not challenged
                    and n < self.max_steps - 1
                    and _states(final.short)
                    and not set(passages) & _shown(steps)
                ):
                    challenged = True
                    steps.append(
                        TraceStep(
                            action="final_answer",
                            arguments=final.model_dump(),
                            thought=turn.text,
                            error="no passage shown",
                        )
                    )
                    if not turn.calls:  # an answer written out as text
                        turns.append(Message("user", UNSUPPORTED))
                    for call in turn.calls:  # every call of a turn gets its result
                        told = UNSUPPORTED if call.name == FINAL_ANSWER.name else "not run"
                        turns.append(ToolResult(call, f"Tool error: {told}"))
                    continue
                steps.append(TraceStep(action="final_answer", arguments={}, thought=turn.text))
                return result(final.answer, "answer", short=final.short, passages=passages)
            for call in turn.calls:
                step, content = await self._call_once(call, turn, made)
                repeats += step.error == "repeated call"
                steps.append(step)
                turns.append(ToolResult(call, content))
        return await self._out_of_steps(opening, steps, usage, document_id, "native")

    async def _call_once(
        self, call: ToolCall, turn: AssistantTurn, made: set[str]
    ) -> tuple[TraceStep, str]:
        """A call, unless the same call was already made: that one is not run again."""
        key = _call_key(call.name, call.arguments)
        if call.error or key not in made:
            made.add(key)
            return await self._call(call, turn)
        step = TraceStep(
            action=call.name, arguments=call.arguments, thought=turn.text, error="repeated call"
        )
        return step, f"Tool error: {REPEATED.format(name=call.name)}"

    async def _call(self, call: ToolCall, turn: AssistantTurn) -> tuple[TraceStep, str]:
        started = time.perf_counter()
        step = TraceStep(action=call.name, arguments=call.arguments, thought=turn.text)
        try:
            if call.error:
                text = f"Tool error: {call.error}"
                step.error = call.error
            elif call.name == FINAL_ANSWER.name:  # only reached when its arguments are invalid
                FinalAnswer.model_validate(call.arguments)
                text = "Tool error: final_answer needs `answer`"  # pragma: no cover
            else:
                result = await self.registry.call(self.ctx, call.name, call.arguments)
                text = step.observation = self._observation(result)
        except (ToolError, ValidationError) as exc:
            step.error = str(exc)
            text = f"Tool error: {exc}"
        step.seconds = time.perf_counter() - started
        return step, text

    async def _sources(
        self, given: list[str], answer: str, steps: list[TraceStep], document_id: str | None
    ) -> list[str]:
        """The passages an answer gives. A requirement it names (req:3) stands for the
        passage that states it, read from the one document the agent looked at."""
        documents = {
            d
            for d in (document_id, *(s.arguments.get("document_id") for s in steps))
            if isinstance(d, str) and d
        }
        sheet = None
        if len(documents) == 1:
            try:
                sheet = (await self.ctx.load(documents.pop())).sheet
            except (ToolError, LookupError):
                sheet = None
        named = [*given, *(m.group(0) for m in _REQ.finditer(answer)), *_PASSAGE.findall(answer)]
        out: list[str] = []
        for raw in named:
            pid = raw.strip().strip("[]").removeprefix("chunk:")
            req = _REQ.fullmatch(pid)
            if req and sheet is not None and int(req.group(1)) < len(sheet.requirements):
                citation = sheet.requirements[int(req.group(1))].citation
                pid = citation.chunk_id if citation else pid
            if pid:
                out.append(pid)
        return list(dict.fromkeys(out))

    @staticmethod
    def _observation(result: Any) -> str:
        text = json.dumps(result, ensure_ascii=False, default=str)
        if len(text) > MAX_OBSERVATION_CHARS:
            text = text[:MAX_OBSERVATION_CHARS] + " ...[truncated]"
        return text

    async def _run_json(self, opening: str, document_id: str | None) -> AgentResult:
        system = AGENT_SYSTEM.format(tools=self.registry.describe())
        messages = [Message("user", opening)]
        steps: list[TraceStep] = []
        usage = Usage()

        made: set[str] = set()  # the calls run so far
        repeats = 0
        challenged = False  # an answer that cites no passage shown is asked back once
        for n in range(self.max_steps):
            if repeats >= MAX_REPEATS:
                messages[-1] = Message("user", f"{messages[-1].content}\n\n{REPEATING}")
            elif n and n == self.max_steps - 1:
                messages[-1] = Message("user", f"{messages[-1].content}\n\n{LAST_STEP}")
            try:
                completion = await self.llm.complete(
                    system=system, messages=messages, schema=AgentAction, max_tokens=MAX_STEP_TOKENS
                )
            except LLMError as exc:
                return AgentResult(
                    answer=f"Agent error: {exc}", steps=steps, usage=usage, stopped="error"
                )
            usage.add(completion.usage)
            action = completion.parsed
            assert action is not None
            messages.append(Message("assistant", action.model_dump_json()))

            if action.action == "final_answer":
                answer = action.answer or ""
                passages = await self._sources(action.passages or [], answer, steps, document_id)
                if (
                    not challenged
                    and n < self.max_steps - 1
                    and _states(action.short or "")
                    and not set(passages) & _shown(steps)
                ):
                    challenged = True
                    steps.append(
                        TraceStep(
                            action="final_answer",
                            arguments={"short": action.short, "answer": answer},
                            thought=action.thought,
                            error="no passage shown",
                        )
                    )
                    messages.append(Message("user", f"Tool error: {UNSUPPORTED}"))
                    continue
                steps.append(TraceStep(action="final_answer", arguments={}, thought=action.thought))
                return AgentResult(
                    answer=answer,
                    short=action.short or "",
                    steps=steps,
                    usage=usage,
                    stopped="answer",
                    passages=passages,
                )

            started = time.perf_counter()
            step = TraceStep(
                action=action.action, arguments=action.arguments, thought=action.thought
            )
            key = _call_key(action.action, action.arguments)
            if key in made:
                repeats += 1
                step.error = "repeated call"
                steps.append(step)
                messages.append(
                    Message("user", f"Tool error: {REPEATED.format(name=action.action)}")
                )
                continue
            made.add(key)
            try:
                result = await self.registry.call(self.ctx, action.action, action.arguments)
                text = self._observation(result)
                step.observation = text
                feedback = f"Observation:\n{text}"
            except ToolError as exc:
                step.error = str(exc)
                feedback = f"Tool error: {exc}"
            step.seconds = time.perf_counter() - started
            steps.append(step)
            messages.append(Message("user", feedback))

        return await self._out_of_steps(opening, steps, usage, document_id, "json")

    async def _out_of_steps(
        self,
        opening: str,
        steps: list[TraceStep],
        usage: Usage,
        document_id: str | None,
        tool_calls: str,
    ) -> AgentResult:
        """The steps ran out with no answer: one last request, without tools, answers
        from what the tools returned, or says that it is not stated. The result still
        says that the agent stopped at the step limit."""
        found = "\n\n".join(
            f"{s.action} {json.dumps(s.arguments, ensure_ascii=False, default=str)}\n{s.observation}"
            for s in steps
            if s.observation
        )[-MAX_CONCLUDE_CHARS:]
        prompt = f"{opening}\n\nTOOL RESULTS\n\n{found or '(none)'}"
        try:
            completion = await self.llm.complete(
                system=CONCLUDE_SYSTEM,
                messages=[Message("user", prompt)],
                schema=_Conclusion,
                max_tokens=MAX_STEP_TOKENS,
            )
        except LLMError as exc:
            log.warning("no answer at the step limit: %s", exc)
            completion = None
        final = FinalAnswer(answer=OUT_OF_STEPS)
        if completion is not None:
            usage.add(completion.usage)
            if (concluded := completion.parsed) is not None:
                final = FinalAnswer(
                    short=concluded.short.strip() if concluded.stated else NOT_STATED,
                    answer=concluded.answer,
                    passages=concluded.passages,
                )
                steps.append(
                    TraceStep(
                        action="final_answer", arguments={}, thought="Answered at the step limit."
                    )
                )
        return AgentResult(
            answer=final.answer,
            short=final.short,
            steps=steps,
            usage=usage,
            stopped="max_steps",
            tool_calls=tool_calls,
            passages=await self._sources(final.passages, final.answer, steps, document_id),
        )
