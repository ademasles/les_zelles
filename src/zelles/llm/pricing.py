"""Price table used for cost estimates (USD per million tokens).

Local providers cost nothing per token, nor do OpenRouter's free variants (model ids
ending in ``:free``). Cloud prices change: override them with
ZELLES_LLM_PRICE_INPUT_PER_MTOK / ZELLES_LLM_PRICE_OUTPUT_PER_MTOK.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

LOCAL_PROVIDERS = frozenset({"ollama", "llamacpp", "vllm", "lmstudio", "fake"})


@dataclass(frozen=True)
class Price:
    input: float
    output: float
    cached_input: float | None = None
    cache_write: float | None = None  # writing the prompt cache (5-minute)


# Anthropic first-party rates, as published on platform.claude.com in December 2026.
KNOWN_PRICES: dict[str, Price] = {
    "anthropic:claude-fable-5-2": Price(8.0, 40.0, 0.20, 10.0),
    "anthropic:claude-opus-5-5": Price(4.0, 20.0, 0.20, 5.0),
    "anthropic:claude-sonnet-5-5": Price(2.0, 10.0, 0.10, 2.50),
    "anthropic:claude-haiku-5-5": Price(0.10, 0.50, 0.01, 0.125),
}


def price_for(provider: str, model: str, *, override: Price | None = None) -> Price | None:
    if override is not None:
        return override
    if provider in LOCAL_PROVIDERS or (provider == "openrouter" and model.endswith(":free")):
        return Price(0.0, 0.0, 0.0)
    return KNOWN_PRICES.get(f"{provider}:{model}")


def cost_usd(
    price: Price | None,
    input_tokens: int,
    output_tokens: int,
    cached: int = 0,
    *,
    written: int = 0,
) -> float | None:
    """USD for one call. ``input_tokens`` counts every input token, cached or written."""
    if price is None:
        return None
    cached_rate = price.cached_input if price.cached_input is not None else price.input
    write_rate = price.cache_write if price.cache_write is not None else price.input
    fresh = max(input_tokens - cached - written, 0)
    total = (
        fresh * price.input
        + cached * cached_rate
        + written * write_rate
        + output_tokens * price.output
    )
    return total / 1_000_000


@dataclass(frozen=True)
class CallPlan:
    """One model call as planned before it is made, in tokens."""

    input_tokens: int
    output_tokens: int
    cached: int = 0  # input read back from the provider's prompt cache
    written: int = 0  # input written to that cache, by the first call of a shared prefix


def planned_cost(price: Price | None, plan: Sequence[CallPlan]) -> float | None:
    """USD for the planned calls; None when the model's price is unknown."""
    if price is None:
        return None
    return sum(
        cost_usd(price, c.input_tokens, c.output_tokens, c.cached, written=c.written) or 0.0
        for c in plan
    )
