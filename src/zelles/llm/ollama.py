"""Ollama through its native `/api/chat` endpoint.

The OpenAI-compatible endpoint cannot set the context window or turn off
reasoning. Both matter on a local GPU: Ollama's default window (4096 tokens on
small cards) silently cuts the start of long prompts, and thinking models such
as granite4 or qwen3 can spend the whole token budget reasoning and return no
JSON at all. A prompt already written in the model's own format goes to
`/api/generate` with `raw` set, so Ollama adds no template around it.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from pydantic import BaseModel

from zelles.domain.spec import Usage
from zelles.llm.base import AssistantTurn, Message, ToolSpec, Turn
from zelles.llm.openai_compat import OpenAICompatibleLLM, function_tools, tool_call
from zelles.llm.pricing import cost_usd


class OllamaLLM(OpenAICompatibleLLM):
    def __init__(
        self, model: str, *, num_ctx: int = 6144, think: bool = False, **kwargs: Any
    ) -> None:
        super().__init__("ollama", model, **kwargs)
        self.base_url = self.base_url.removesuffix("/v1")
        self.context_tokens = num_ctx
        self.think = think

    @property
    def chat_url(self) -> str:
        return f"{self.base_url}/api/chat"

    @property
    def completion_url(self) -> str:
        return f"{self.base_url}/api/generate"

    def _prompt_payload(self, prompt: str, max_tokens: int, stop: Sequence[str]) -> dict[str, Any]:
        options: dict[str, Any] = {
            "temperature": 0,
            "num_predict": max_tokens,
            "num_ctx": self.context_tokens,
        }
        if stop:
            options["stop"] = list(stop)
        return {
            "model": self.model,
            "prompt": prompt,
            "raw": True,
            "stream": False,
            "options": options,
        }

    def _prompt_text(self, data: dict[str, Any]) -> str:
        return str(data.get("response") or "")

    def _payload(
        self, chat: list[dict[str, str]], schema: type[BaseModel] | None, max_tokens: int
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": chat,
            "stream": False,
            "think": self.think,
            "options": {
                "temperature": 0,
                "num_predict": max_tokens,
                "num_ctx": self.context_tokens,
            },
        }
        if schema is not None:
            payload["format"] = (
                schema.model_json_schema() if self._json_schema_supported else "json"
            )
        return payload

    def _reply_text(self, data: dict[str, Any]) -> str:
        return str((data.get("message") or {}).get("content") or "")

    def _tools_payload(
        self, chat: list[dict[str, Any]], tools: list[ToolSpec], max_tokens: int
    ) -> dict[str, Any]:
        return {
            "model": self.model,
            "messages": chat,
            "tools": function_tools(tools),
            "stream": False,
            "think": self.think,
            "options": {
                "temperature": 0,
                "num_predict": max_tokens,
                "num_ctx": self.context_tokens,
            },
        }

    def _tool_messages(self, turns: list[Turn]) -> list[dict[str, Any]]:
        # Ollama's own format: arguments as objects, tool results named by the tool.
        out: list[dict[str, Any]] = []
        for turn in turns:
            if isinstance(turn, Message):
                out.append({"role": turn.role, "content": turn.content})
            elif isinstance(turn, AssistantTurn):
                message: dict[str, Any] = {"role": "assistant", "content": turn.text}
                if turn.calls:
                    message["tool_calls"] = [
                        {"function": {"name": c.name, "arguments": c.arguments}} for c in turn.calls
                    ]
                out.append(message)
            else:
                out.append({"role": "tool", "content": turn.content, "tool_name": turn.call.name})
        return out

    def _assistant_turn(self, data: dict[str, Any]) -> AssistantTurn:
        message = data.get("message") or {}
        calls = [
            tool_call(
                str(raw.get("id") or f"call_{i}"),
                str((raw.get("function") or {}).get("name") or ""),
                (raw.get("function") or {}).get("arguments"),
            )
            for i, raw in enumerate(message.get("tool_calls") or [])
        ]
        return AssistantTurn(text=str(message.get("content") or ""), calls=tuple(calls))

    def _account(self, usage: Usage, data: dict[str, Any]) -> None:
        prompt = int(data.get("prompt_eval_count") or 0)
        completion = int(data.get("eval_count") or 0)
        call = Usage(calls=1, input_tokens=prompt, output_tokens=completion)
        call.cost_usd = cost_usd(self.price, prompt, completion, 0)
        usage.add(call)
