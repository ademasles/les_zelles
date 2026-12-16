"""Typed application settings, loaded from environment variables and `.env`.

Every setting can be overridden with an environment variable prefixed with
``ZEAL_`` (for example ``ZEAL_LLM_MODEL=ollama:qwen3:8b``).
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from zeal.i18n import Lang


class Settings(BaseSettings):
    """Runtime configuration for the API, worker, CLI and MCP server."""

    model_config = SettingsConfigDict(
        env_prefix="ZEAL_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # ------------------------------------------------------------------ storage
    data_dir: Path = Field(default=Path("./data"), description="Uploaded files and artifacts.")
    database_url: str = Field(
        default="",
        description="SQLAlchemy URL. Defaults to a SQLite file inside data_dir.",
    )

    # ---------------------------------------------------------------------- LLM
    llm_model: str = Field(
        default="none",
        description=(
            "Model used for extraction and Q&A, as 'provider:model'. "
            "Examples: 'ollama:qwen3:8b', 'llamacpp:local', 'openai:gpt-4.1-mini', "
            "'anthropic:claude-opus-5-5', 'none' (rules-only, no LLM)."
        ),
    )
    llm_base_url: str | None = Field(
        default=None, description="Override the provider's base URL (OpenAI-compatible servers)."
    )
    llm_api_key: SecretStr | None = Field(default=None, description="API key for cloud providers.")
    llm_timeout_s: float | None = Field(
        default=None,
        description="Seconds to wait for one LLM reply. Defaults to 600: a local GPU, or a "
        "cloud model writing out a whole lot, can take minutes.",
    )
    llm_max_retries: int = 2
    llm_concurrency: int = Field(
        default=2, description="Parallel LLM calls. Use 1 for a single local GPU."
    )
    llm_max_output_tokens: int = 4096
    llm_effort: Literal["low", "medium", "high", "xhigh", "max"] | None = Field(
        default=None,
        description="Anthropic only: how much the model thinks before it answers. Unset: "
        "the model's own default. Thinking is billed as output.",
    )
    llm_context_tokens: int | None = Field(
        default=None,
        description="The model's context window in tokens, when the provider does not "
        "say it. Set it for a cloud model so it reads the whole joinery lot.",
    )
    ollama_num_ctx: int = Field(
        default=6144,
        description="Context window requested from Ollama. Its own default is often 4096, "
        "too small for CCTP passages.",
    )
    ollama_think: bool = Field(
        default=False, description="Let Ollama thinking models reason before answering."
    )
    llm_price_input_per_mtok: float | None = Field(
        default=None, description="USD per million input tokens, to override the built-in table."
    )
    llm_price_output_per_mtok: float | None = None
    llm_max_cost_usd: float | None = Field(
        default=None,
        ge=0,
        description="Leave the model out of a tender whose estimated cost is above this "
        "many dollars, or whose cost cannot be estimated. Unset: no limit.",
    )
    llm_reader: Literal["groups", "articles"] = Field(
        default="groups",
        description="How the model reads: 'groups' asks a chat model for groups of fields "
        "over retrieved passages; 'articles' has a small extraction model (NuExtract3) copy "
        "the free-text fields from each article, on a server that takes raw prompts.",
    )
    reader_fields: str | None = Field(
        default=None,
        description="Comma-separated fields the article reader answers for; all its "
        "free-text fields when unset.",
    )
    reader_examples: Path | None = Field(
        default=None,
        description="Worked examples for the article reader, from `zeal corpus examples`. "
        "The file holds tender text: keep it out of any repository.",
    )
    reader_keeps_rules: bool = Field(
        default=True,
        description="Keep the rules' values for the reader's fields that no span restates. "
        "Off: the reader alone answers for its fields.",
    )

    # ---------------------------------------------------------------- retrieval
    embedding_model: str = Field(
        default="none",
        description=(
            "Embeddings for hybrid search, as 'provider:model'. "
            "'none' uses BM25 only (zero cost). Example: 'ollama:bge-m3'."
        ),
    )
    embedding_base_url: str | None = None
    retrieval_top_k: int = 6
    joinery_focus: bool = Field(
        default=True,
        description="In a CCTP covering every trade, extract from the joinery lots only.",
    )
    rules_enabled: bool = Field(
        default=True,
        description="Run the rules engine. Turn it off only to measure a model on its own.",
    )
    recap_template: Path | None = Field(
        default=None,
        description=(
            "TOML file, or folder of them, with the company's recap forms; "
            "one row per catalogue field when unset."
        ),
    )
    lang: Lang = Field(
        default="fr",
        description="Language of the recap workbook and the web app: fr or en. The web app's "
        "switch and a request's ?lang= choose another.",
    )
    recap_check_below: float = Field(
        default=0.4,
        ge=0.0,
        le=1.0,
        description=(
            "Recap lines from a rule right less often than this on the public train "
            "tenders are offered as lines to check, not shown in the cells; 0 shows them all."
        ),
    )

    # ---------------------------------------------------------------- ingestion
    parser: Literal["auto", "pdfium", "docling"] = "auto"
    ocr_enabled: bool = Field(
        default=True, description="OCR pages without text, with Tesseract or else Docling."
    )
    ocr_language: str = "fra"
    chunk_max_chars: int = 2400
    max_upload_mb: int = 50
    max_folder_mb: int = Field(
        default=1000, description="Largest tender folder (DCE) taken at once, unpacked."
    )
    retention_days: float | None = Field(
        default=None,
        gt=0,
        description="If set, documents are deleted, with their analysis and review, "
        "this many days after they were added.",
    )

    # ---------------------------------------------------------------------- API
    api_key: SecretStr | None = Field(
        default=None,
        description="If set, every API call must send it as 'X-API-Key'; a browser may read "
        "with the session cookie POST /api/v1/session sets.",
    )
    allowed_hosts: list[str] = Field(
        default_factory=list,
        description="Names the server is reached by, beside localhost: a request whose Host "
        "header names another is refused. '*.example.fr' covers a domain; '*' turns the "
        "check off.",
    )
    labs: bool = Field(
        default=False,
        description="Show the features still being proven: free questions and the agent, "
        "the knowledge graph, the product check, the tool API and the MCP server.",
    )
    cors_origins: list[str] = Field(
        default_factory=list,
        description="Other sites whose pages may call the API from a browser.",
    )
    log_level: str = "INFO"
    log_json: bool = False
    log_file: bool = Field(
        default=True,
        description="The server keeps a rotating log file in <data_dir>/logs, with no tender text.",
    )

    @property
    def resolved_database_url(self) -> str:
        if self.database_url:
            return self.database_url
        return f"sqlite:///{(self.data_dir / 'zeal.db').resolve()}"


@lru_cache
def get_settings() -> Settings:
    """Return the process-wide settings (cached)."""
    return Settings()
