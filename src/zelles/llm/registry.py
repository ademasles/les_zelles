"""Build LLM and embedding clients from 'provider:model' strings."""

from __future__ import annotations

import ipaddress
from urllib.parse import urlsplit

from zelles.config import Settings
from zelles.llm.base import LLM, Embedder, LLMError
from zelles.llm.openai_compat import (
    PRESETS,
    OpenAICompatibleEmbedder,
    OpenAICompatibleLLM,
    default_base_url,
)
from zelles.llm.pricing import Price

NONE_VALUES = frozenset({"", "none", "rules", "off"})
# A local GPU, and a cloud model writing out a whole lot, can each take minutes per reply.
DEFAULT_TIMEOUT_S = 600.0


_LOCAL_DOMAINS = (".local", ".lan", ".internal", ".home.arpa")


def is_local_host(host: str) -> bool:
    """A host on this computer or its own network: loopback, a private address, or a local name."""
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return host == "localhost" or "." not in host or host.endswith(_LOCAL_DOMAINS)
    return address.is_loopback or address.is_private or address.is_link_local


def sends_text_to(spec: str, base_url: str | None = None) -> str | None:
    """The host a model or embedding spec sends the tender text to; None when it stays local.

    Local means this computer or its own network (see ``is_local_host``). Anthropic models
    always run on Anthropic's API; the others at their base URL, or their preset's.
    """
    if spec.strip().lower() in NONE_VALUES:
        return None
    provider, _ = split_spec(spec)
    if provider in ("hash", "fake"):
        return None
    if provider == "anthropic":
        return "api.anthropic.com"
    host = urlsplit(base_url or default_base_url(provider)).hostname or ""
    return None if is_local_host(host) else host


def text_destinations(settings: Settings) -> list[str]:
    """Every host outside this computer's network that an analysis sends the tender text to."""
    hosts = {
        sends_text_to(settings.llm_model, settings.llm_base_url),
        sends_text_to(settings.embedding_model, settings.embedding_base_url),
    }
    return sorted(h for h in hosts if h)


def split_spec(spec: str) -> tuple[str, str]:
    """'ollama:qwen3:8b' -> ('ollama', 'qwen3:8b')."""
    provider, sep, model = spec.partition(":")
    if not sep or not model:
        raise LLMError(f"model must look like 'provider:model', got {spec!r}")
    return provider.lower(), model


def create_llm(spec: str, settings: Settings) -> LLM | None:
    """Return an LLM client, or None for rules-only mode."""
    if spec.strip().lower() in NONE_VALUES:
        return None
    provider, model = split_spec(spec)
    api_key = settings.llm_api_key.get_secret_value() if settings.llm_api_key else None
    timeout_s = settings.llm_timeout_s or DEFAULT_TIMEOUT_S
    price = None
    if (
        settings.llm_price_input_per_mtok is not None
        and settings.llm_price_output_per_mtok is not None
    ):
        price = Price(settings.llm_price_input_per_mtok, settings.llm_price_output_per_mtok)
    if provider == "anthropic":
        from zelles.llm.anthropic_llm import AnthropicLLM  # noqa: PLC0415

        return AnthropicLLM(
            model,
            api_key=api_key,
            timeout_s=timeout_s,
            max_retries=settings.llm_max_retries,
            max_output_tokens=settings.llm_max_output_tokens,
            price=price,
            context_tokens=settings.llm_context_tokens or 200_000,
            effort=settings.llm_effort,
        )
    if provider == "ollama":
        from zelles.llm.ollama import OllamaLLM  # noqa: PLC0415

        return OllamaLLM(
            model,
            num_ctx=settings.ollama_num_ctx,
            think=settings.ollama_think,
            base_url=settings.llm_base_url,
            timeout_s=timeout_s,
            max_retries=settings.llm_max_retries,
            max_output_tokens=settings.llm_max_output_tokens,
            price=price,
        )
    if provider not in PRESETS:
        known = ", ".join(sorted([*PRESETS, "anthropic"]))
        raise LLMError(f"unknown provider {provider!r}; use one of: {known}")
    return OpenAICompatibleLLM(
        provider,
        model,
        base_url=settings.llm_base_url,
        api_key=api_key,
        timeout_s=timeout_s,
        max_retries=settings.llm_max_retries,
        max_output_tokens=settings.llm_max_output_tokens,
        price=price,
        context_tokens=settings.llm_context_tokens,
    )


def create_embedder(spec: str, settings: Settings) -> Embedder | None:
    if spec.strip().lower() in NONE_VALUES:
        return None
    provider, model = split_spec(spec)
    if provider == "hash":
        from zelles.llm.fake import HashEmbedder  # noqa: PLC0415

        return HashEmbedder()
    api_key = settings.llm_api_key.get_secret_value() if settings.llm_api_key else None
    return OpenAICompatibleEmbedder(
        provider, model, base_url=settings.embedding_base_url, api_key=api_key
    )
