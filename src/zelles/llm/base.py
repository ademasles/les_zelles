"""Provider-agnostic LLM interface.

The rest of the code depends only on :class:`LLM` and :class:`Embedder`.
Adapters exist for every OpenAI-compatible server (Ollama, llama.cpp, vLLM,
LM Studio, OpenAI, Mistral, Gemini, OpenRouter...) and for Anthropic.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal, Protocol, TypeVar, runtime_checkable

from pydantic import BaseModel

from zelles.domain.spec import Usage

T = TypeVar("T", bound=BaseModel)


class LLMError(RuntimeError):
    """Raised when a provider call fails after retries or returns unusable output."""


@dataclass(frozen=True)
class Message:
    role: Literal["user", "assistant"]
    content: str


@dataclass
class Completion[T: BaseModel]:
    text: str
    parsed: T | None
    usage: Usage = field(default_factory=Usage)
    model: str = ""


class LLM(Protocol):
    """A chat model that can return validated structured output."""

    name: str

    async def complete(
        self,
        *,
        system: str,
        messages: list[Message],
        schema: type[T] | None = None,
        max_tokens: int | None = None,
    ) -> Completion[T]: ...

    async def aclose(self) -> None: ...


@dataclass(frozen=True)
class ToolSpec:
    """A tool as a model sees it: name, what it does, and its arguments' JSON schema."""

    name: str
    description: str
    parameters: dict[str, Any]


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any]
    error: str = ""  # the arguments were not valid JSON: the tool is not run, the model is told


@dataclass(frozen=True)
class AssistantTurn:
    """What the model said in one step: text, tool calls, or both."""

    text: str
    calls: tuple[ToolCall, ...] = ()


@dataclass(frozen=True)
class ToolResult:
    call: ToolCall
    content: str


Turn = Message | AssistantTurn | ToolResult


@runtime_checkable
class ToolCaller(Protocol):
    """A chat model that calls tools natively (function calling)."""

    name: str

    async def call_tools(
        self,
        *,
        system: str,
        turns: list[Turn],
        tools: list[ToolSpec],
        max_tokens: int | None = None,
    ) -> tuple[AssistantTurn, Usage]: ...


class Embedder(Protocol):
    name: str

    async def embed(self, texts: list[str]) -> list[list[float]]: ...

    async def aclose(self) -> None: ...
