"""The Anthropic adapter against a fake client: no network, no key."""

from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import BaseModel, ValidationError

pytest.importorskip("anthropic")

from zelles.llm.anthropic_llm import STREAMED_MAX_TOKENS, AnthropicLLM
from zelles.llm.base import LLMError, Message


class Answer(BaseModel):
    value: str


def _final(parsed: Answer) -> SimpleNamespace:
    return SimpleNamespace(
        content=[SimpleNamespace(type="text", text=parsed.model_dump_json())],
        stop_reason="end_turn",
        parsed_output=parsed,
        usage=SimpleNamespace(
            input_tokens=100,
            output_tokens=50,
            cache_read_input_tokens=1_000,
            cache_creation_input_tokens=0,
        ),
    )


class _Stream:
    def __init__(self, result: object) -> None:
        self.result = result

    async def __aenter__(self) -> "_Stream":
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None

    async def get_final_message(self) -> object:
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


class _Messages:
    def __init__(self, result: object) -> None:
        self.result = result
        self.calls: list[dict[str, Any]] = []

    def stream(self, **kwargs: Any) -> _Stream:
        self.calls.append(kwargs)
        return _Stream(self.result)


async def _llm(model: str, result: object, **options: Any) -> tuple[AnthropicLLM, _Messages]:
    llm = AnthropicLLM(model, api_key="test", **options)
    await llm.aclose()  # the real client is never used
    fake = _Messages(result)
    llm._client = SimpleNamespace(beta=SimpleNamespace(messages=fake))
    return llm, fake


async def test_structured_answers_stream_with_room_to_think() -> None:
    llm, fake = await _llm("claude-fable-5-2", _final(Answer(value="PVC")), effort="high")
    result = await llm.complete(
        system="s", messages=[Message("user", "u")], schema=Answer, max_tokens=16_000
    )
    assert result.parsed == Answer(value="PVC")
    call = fake.calls[0]
    assert call["output_format"] is Answer
    assert call["max_tokens"] == STREAMED_MAX_TOKENS  # thinking counts against it
    assert call["output_config"] == {"effort": "high"}
    assert call["fallbacks"] == "default" and call["betas"]
    assert result.usage.cached_input_tokens == 1_000
    assert result.usage.cost_usd is not None and result.usage.cost_usd > 0


async def test_the_model_default_effort_is_kept_unless_set() -> None:
    llm, fake = await _llm("claude-opus-5-5", _final(Answer(value="PVC")))
    await llm.complete(system="s", messages=[Message("user", "u")], schema=Answer)
    assert "output_config" not in fake.calls[0]


async def test_an_answer_cut_short_is_an_llm_error_not_a_crash() -> None:
    try:
        Answer.model_validate_json('{"value": "PV')
    except ValidationError as error:
        cut = error
    llm, _ = await _llm("claude-sonnet-5-5", cut)
    with pytest.raises(LLMError, match="not valid JSON"):
        await llm.complete(system="s", messages=[Message("user", "u")], schema=Answer)
