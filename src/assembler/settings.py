"""Runtime configuration.

Content lives in YAML under curriculum/; everything environment-specific comes from
environment variables (or a local .env that is never committed). See docs/design.md §7.
"""

import os
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


def _default_root() -> Path:
    """The directory holding curriculum/, docs/, migrations/ and web/.

    From a source checkout that is the repository root (two levels above this
    package). Inside the image the package is installed into the virtualenv and those
    directories sit in the working directory, /app, so the current directory is used.
    `ASSEMBLER_ROOT` overrides both.
    """
    if env := os.environ.get("ASSEMBLER_ROOT"):
        return Path(env).resolve()
    source_root = Path(__file__).resolve().parents[2]
    if (source_root / "curriculum" / "stages.yaml").is_file():
        return source_root
    return Path.cwd()


ROOT = _default_root()


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="ASSEMBLER_", env_file=".env", extra="ignore")

    host: str = "127.0.0.1"
    port: int = 8000
    curriculum: Path = ROOT / "curriculum" / "stages.yaml"
    skeletons_dir: Path = ROOT / "curriculum" / "skeletons"
    lessons_root: Path = ROOT
    web_dir: Path = ROOT / "web"

    # Backing stores. Projects, gate results and pipeline checkpoints live in Postgres;
    # `store=memory` runs without it (tests do this), and an unreachable Postgres falls
    # back to memory with a logged error. Redis arrives with iteration 4.
    store: Literal["postgres", "memory"] = "postgres"
    database_url: str = "postgresql://assembler:assembler@localhost:5433/assembler"
    database_schema: str | None = None  # a search_path for tests; None means public
    migrations_dir: Path = ROOT / "migrations"
    redis_url: str = "redis://localhost:6379/0"

    # Model providers. The Anthropic SDK resolves its own credentials (ANTHROPIC_API_KEY
    # or an `ant auth login` profile); set anthropic_api_key only to override that.
    default_provider: str = "claude"
    anthropic_api_key: str | None = None
    claude_model: str = "claude-opus-5-5"
    claude_effort: str = "medium"
    ollama_url: str = "http://localhost:11434"
    ollama_model: str = "llama3.2:3b"
    ollama_embed_model: str = "nomic-embed-text"
    ollama_num_ctx: int = 8192  # Ollama's default window is too small for grounded prompts
    # Ollama's default is unbounded; a runaway JSON answer then runs until the context is
    # full, which is minutes on an 8B model. A tutor answer never needs this many tokens.
    ollama_num_predict: int = 1536
    structured_max_attempts: int = 3

    # Retrieval. The lessons and the design document are always in the corpus;
    # corpus_dirs adds directories of the user's own notes. Embeddings come from the
    # provider named here (the Claude API has none). The embedding dimension is fixed by
    # migrations/002_retrieval.sql; a different model means a new migration.
    corpus_dirs: list[Path] = []
    embed_provider: str = "ollama"
    embedding_dimensions: int = 768
    reranker: Literal["llm", "cross-encoder", "none"] = "llm"
    rerank_provider: str | None = None  # None: the default provider
    cross_encoder_model: str = "cross-encoder/ms-marco-MiniLM-L-6-v2"
    retrieval_candidates: int = 20  # first pass size per signal, before fusion
    rerank_candidates: int = 10  # how many fused candidates the reranker reads
    retrieval_k: int = 6  # passages the tutor reads
    ingest_on_start: bool = True

    # Caches and safeguards. Redis holds the exact and semantic caches; unreachable Redis
    # falls back to a memory cache, `off` disables caching (evaluation runs want that).
    cache: Literal["redis", "memory", "off"] = "redis"
    cache_ttl_seconds: int = 86400
    semantic_threshold: float = 0.95  # cosine similarity for a semantic cache hit
    provider_timeout_seconds: float = 120.0
    breaker_failures: int = 5
    breaker_reset_seconds: float = 30.0

    # Operations. Traces are always kept in process (the last trace_store_size); an OTLP
    # endpoint exports them too (Jaeger: http://localhost:4318; Langfuse: its
    # /api/public/otel URL with otlp_headers "Authorization=Basic ..."). The router is a
    # provider named `auto` over the two named here. Budgets are what /api/operations
    # measures against.
    otlp_endpoint: str | None = None
    otlp_headers: str | None = None
    trace_store_size: int = 200
    router_small: str = "ollama"
    router_large: str = "claude"
    router_confidence: float = 0.6  # a structured draft under this is escalated
    router_long_prompt_tokens: int = 3000  # a stream or completion over this goes large
    judge_provider: str | None = None  # None: the provider being evaluated judges itself
    evals_dir: Path = ROOT / "evals"
    budget_cost_per_question_usd: float = 0.02
    budget_latency_p95_ms: float = 30000.0
    budget_availability: float = 0.99


def get_settings() -> Settings:
    return Settings()
