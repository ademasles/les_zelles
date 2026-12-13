import json

import httpx
import pytest
import respx
from pydantic import BaseModel

from zelles.config import Settings
from zelles.llm.base import (
    AssistantTurn,
    LLMError,
    Message,
    ToolCall,
    ToolCaller,
    ToolResult,
    ToolSpec,
)
from zelles.llm.ollama import OllamaLLM
from zelles.llm.openai_compat import OpenAICompatibleLLM, extract_json
from zelles.llm.registry import create_llm, sends_text_to, split_spec, text_destinations

URL = "http://llm.test/v1/chat/completions"


class Out(BaseModel):
    value: int


def _reply(content: str, prompt: int = 10, completion: int = 5) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "choices": [{"message": {"content": content}}],
            "usage": {"prompt_tokens": prompt, "completion_tokens": completion},
        },
    )


def test_split_spec_keeps_model_tags() -> None:
    assert split_spec("ollama:qwen3:8b") == ("ollama", "qwen3:8b")
    with pytest.raises(LLMError):
        split_spec("qwen3")


def test_registry() -> None:
    settings = Settings(llm_model="none")
    assert create_llm("none", settings) is None
    llm = create_llm("ollama:qwen3:8b", settings)
    assert llm is not None and llm.name == "ollama:qwen3:8b"
    with pytest.raises(LLMError):
        create_llm("acme:model", settings)


def test_extract_json_tolerates_fences() -> None:
    assert extract_json('```json\n{"value": 3}\n```') == {"value": 3}
    assert extract_json('Sure! {"value": 4} done') == {"value": 4}


@respx.mock
async def test_structured_output_with_local_pricing() -> None:
    route = respx.post(URL).mock(return_value=_reply('{"value": 7}'))
    llm = OpenAICompatibleLLM("ollama", "qwen3:8b", base_url="http://llm.test/v1")
    result = await llm.complete(system="s", messages=[Message("user", "u")], schema=Out)
    assert result.parsed == Out(value=7)
    assert result.usage.cost_usd == 0.0
    sent = route.calls[0].request.read()
    assert b'"json_schema"' in sent and b'"temperature":0' in sent


@respx.mock
async def test_repair_round_trip() -> None:
    respx.post(URL).mock(side_effect=[_reply('{"value": "seven"}'), _reply('{"value": 7}')])
    llm = OpenAICompatibleLLM("vllm", "m", base_url="http://llm.test/v1")
    result = await llm.complete(system="s", messages=[Message("user", "u")], schema=Out)
    assert result.parsed == Out(value=7)
    assert result.usage.calls == 2


@respx.mock
async def test_falls_back_to_json_mode() -> None:
    route = respx.post(URL).mock(
        side_effect=[
            httpx.Response(400, text="response_format json_schema unsupported"),
            _reply('{"value": 1}'),
        ]
    )
    llm = OpenAICompatibleLLM("llamacpp", "m", base_url="http://llm.test/v1")
    result = await llm.complete(system="s", messages=[Message("user", "u")], schema=Out)
    assert result.parsed == Out(value=1)
    assert b'"json_object"' in route.calls[1].request.read()


@respx.mock
async def test_retries_then_fails() -> None:
    respx.post(URL).mock(return_value=httpx.Response(503, text="busy"))
    llm = OpenAICompatibleLLM("openai", "m", base_url="http://llm.test/v1", max_retries=1)
    with pytest.raises(LLMError, match="503"):
        await llm.complete(system="s", messages=[Message("user", "u")])


def test_replies_get_minutes_unless_the_timeout_is_pinned() -> None:
    settings = Settings(llm_model="none")
    local = create_llm("llamacpp:local", settings)
    cloud = create_llm("openai:m", settings)
    assert isinstance(local, OpenAICompatibleLLM) and local.timeout_s == 600
    assert isinstance(cloud, OpenAICompatibleLLM) and cloud.timeout_s == 600
    pinned = create_llm("ollama:m", Settings(llm_model="none", llm_timeout_s=30))
    assert isinstance(pinned, OpenAICompatibleLLM) and pinned.timeout_s == 30


@respx.mock
async def test_read_timeout_is_reported_and_not_retried() -> None:
    route = respx.post(URL).mock(side_effect=httpx.ReadTimeout("slow"))
    llm = OpenAICompatibleLLM("ollama", "m", base_url="http://llm.test/v1", timeout_s=5)
    with pytest.raises(LLMError, match="no reply within 5 s"):
        await llm.complete(system="s", messages=[Message("user", "u")])
    assert route.call_count == 1


OLLAMA_CHAT = "http://ollama.test/api/chat"


def _ollama_reply(content: str) -> httpx.Response:
    return httpx.Response(
        200,
        json={"message": {"content": content}, "prompt_eval_count": 12, "eval_count": 4},
    )


@respx.mock
async def test_ollama_uses_native_chat_without_thinking() -> None:
    route = respx.post(OLLAMA_CHAT).mock(return_value=_ollama_reply('{"value": 3}'))
    llm = create_llm(
        "ollama:granite4.2:8b",
        Settings(llm_model="none", llm_base_url="http://ollama.test/v1", ollama_num_ctx=16384),
    )
    assert isinstance(llm, OllamaLLM)
    result = await llm.complete(system="s", messages=[Message("user", "u")], schema=Out)
    assert result.parsed == Out(value=3)
    assert (result.usage.input_tokens, result.usage.output_tokens) == (12, 4)
    sent = json.loads(route.calls[0].request.read())
    assert sent["think"] is False and sent["stream"] is False
    assert sent["options"] == {"temperature": 0, "num_predict": 4096, "num_ctx": 16384}
    assert sent["format"]["properties"]["value"]["type"] == "integer"


@respx.mock
async def test_ollama_falls_back_to_json_format() -> None:
    route = respx.post(OLLAMA_CHAT).mock(
        side_effect=[httpx.Response(400, text="invalid format"), _ollama_reply('{"value": 1}')]
    )
    llm = OllamaLLM("m", base_url="http://ollama.test")
    result = await llm.complete(system="s", messages=[Message("user", "u")], schema=Out)
    assert result.parsed == Out(value=1)
    assert json.loads(route.calls[1].request.read())["format"] == "json"


def test_cache_writes_and_reads_are_priced_apart() -> None:
    from zelles.llm.pricing import cost_usd, price_for

    price = price_for("anthropic", "claude-opus-5-5")
    assert price is not None
    # 1,000 fresh, 2,000 read from the cache, 3,000 written to it, 100 out.
    cost = cost_usd(price, 6_000, 100, 2_000, written=3_000)
    expected = (1_000 * 4.0 + 2_000 * 0.20 + 3_000 * 5.0 + 100 * 20.0) / 1_000_000
    assert cost is not None and abs(cost - expected) < 1e-12


def test_planned_calls_are_priced_like_made_ones() -> None:
    from zelles.llm.pricing import CallPlan, Price, cost_usd, planned_cost, price_for

    assert price_for("openrouter", "vendor/model:free") == Price(0.0, 0.0, 0.0)
    assert price_for("openrouter", "vendor/model") is None
    plan = [CallPlan(5_000, 300, written=4_000), CallPlan(5_100, 400, cached=4_000)]
    price = price_for("anthropic", "claude-sonnet-5-5")
    made = cost_usd(price, 5_000, 300, written=4_000), cost_usd(price, 5_100, 400, 4_000)
    assert planned_cost(price, plan) == sum(c or 0.0 for c in made)
    assert planned_cost(None, plan) is None


def test_cloud_models_declare_a_window_that_holds_a_whole_lot() -> None:
    pytest.importorskip("anthropic")
    claude = create_llm("anthropic:claude-opus-5-5", Settings(llm_model="none", llm_api_key="k"))
    assert getattr(claude, "context_tokens", 0) >= 200_000
    unknown = create_llm("openai:m", Settings(llm_model="none"))
    assert getattr(unknown, "context_tokens", None) is None
    told = create_llm("openai:m", Settings(llm_model="none", llm_context_tokens=128_000))
    assert getattr(told, "context_tokens", None) == 128_000


LOOKUP = ToolSpec(
    "lookup",
    "Find a value.",
    {"type": "object", "properties": {"field": {"type": "string"}}, "required": ["field"]},
)


@respx.mock
async def test_native_tool_calls_round_trip() -> None:
    route = respx.post(URL).mock(
        return_value=httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": None,
                            "tool_calls": [
                                {
                                    "id": "call_9",
                                    "type": "function",
                                    "function": {"name": "lookup", "arguments": '{"field": "uw"}'},
                                },
                                {
                                    "id": "call_10",
                                    "type": "function",
                                    "function": {"name": "lookup", "arguments": "{oops"},
                                },
                            ],
                        }
                    }
                ],
                "usage": {"prompt_tokens": 30, "completion_tokens": 8},
            },
        )
    )
    llm = OpenAICompatibleLLM("llamacpp", "qwen3.5-4b", base_url="http://llm.test/v1")
    assert isinstance(llm, ToolCaller)
    asked = ToolCall("call_1", "lookup", {"field": "aev"})
    turns = [
        Message("user", "Quel Uw ?"),
        AssistantTurn("", (asked,)),
        ToolResult(asked, '{"value": "A*4"}'),
    ]
    turn, usage = await llm.call_tools(system="s", turns=turns, tools=[LOOKUP])
    assert turn.text == ""
    assert turn.calls[0] == ToolCall("call_9", "lookup", {"field": "uw"})
    assert turn.calls[1].error.startswith("arguments are not valid JSON")
    assert (usage.input_tokens, usage.output_tokens) == (30, 8)
    sent = json.loads(route.calls[0].request.read())
    assert sent["tools"][0]["function"]["name"] == "lookup" and sent["tool_choice"] == "auto"
    assert sent["messages"][0] == {"role": "system", "content": "s"}
    assistant, result = sent["messages"][2:]
    assert assistant["content"] is None
    assert json.loads(assistant["tool_calls"][0]["function"]["arguments"]) == {"field": "aev"}
    assert result == {"role": "tool", "tool_call_id": "call_1", "content": '{"value": "A*4"}'}


@respx.mock
async def test_refused_tools_raise() -> None:
    respx.post(URL).mock(
        return_value=httpx.Response(400, json={"error": "model does not support tools"})
    )
    llm = OpenAICompatibleLLM("ollama", "tiny", base_url="http://llm.test/v1")
    with pytest.raises(LLMError, match=r"HTTP 400.*tools"):
        await llm.call_tools(system="s", turns=[Message("user", "u")], tools=[LOOKUP])


@respx.mock
async def test_ollama_native_tool_calls() -> None:
    route = respx.post(OLLAMA_CHAT).mock(
        return_value=httpx.Response(
            200,
            json={
                "message": {
                    "content": "Je cherche.",
                    "tool_calls": [{"function": {"name": "lookup", "arguments": {"field": "uw"}}}],
                },
                "prompt_eval_count": 40,
                "eval_count": 6,
            },
        )
    )
    llm = OllamaLLM("qwen3.5:9b", base_url="http://ollama.test")
    asked = ToolCall("call_0", "lookup", {"field": "aev"})
    turns = [Message("user", "u"), AssistantTurn("", (asked,)), ToolResult(asked, "A*4")]
    turn, usage = await llm.call_tools(system="s", turns=turns, tools=[LOOKUP])
    assert turn == AssistantTurn("Je cherche.", (ToolCall("call_0", "lookup", {"field": "uw"}),))
    assert (usage.input_tokens, usage.output_tokens) == (40, 6)
    sent = json.loads(route.calls[0].request.read())
    assert sent["stream"] is False and sent["think"] is False
    assert sent["messages"][2]["tool_calls"][0]["function"]["arguments"] == {"field": "aev"}
    assert sent["messages"][3] == {"role": "tool", "content": "A*4", "tool_name": "lookup"}


@pytest.mark.parametrize(
    ("spec", "base_url", "host"),
    [
        ("none", None, None),
        ("rules", None, None),
        ("hash:test", None, None),
        ("ollama:qwen3:8b", None, None),
        ("ollama:qwen3:8b", "http://192.168.1.20:11434", None),
        ("ollama:qwen3:8b", "http://host.docker.internal:11434", None),
        ("ollama:qwen3:8b", "http://gpu-box:11434", None),
        ("vllm:model", "http://[::1]:8000/v1", None),
        ("ollama:qwen3:8b", "https://gpu.example.com", "gpu.example.com"),
        ("openrouter:nvidia/model:free", None, "openrouter.ai"),
        ("openai-compatible:model", "https://api.together.xyz/v1", "api.together.xyz"),
        ("anthropic:claude-sonnet-5-5", "http://localhost:8000", "api.anthropic.com"),
    ],
)
def test_where_a_model_sends_the_tender_text(
    spec: str, base_url: str | None, host: str | None
) -> None:
    assert sends_text_to(spec, base_url) == host


def test_an_ollama_host_set_in_the_environment_counts(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OLLAMA_HOST", "gpu.example.com:11434")
    assert sends_text_to("ollama:qwen3:8b") == "gpu.example.com"


def test_every_host_an_analysis_sends_text_to() -> None:
    cloud = Settings(llm_model="openrouter:nvidia/model:free", embedding_model="openai:small")
    assert text_destinations(cloud) == ["api.openai.com", "openrouter.ai"]
    assert text_destinations(Settings(llm_model="ollama:qwen3:8b", embedding_model="none")) == []
