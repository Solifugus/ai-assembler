"""Runtime configuration.

Content lives in YAML under curriculum/; everything environment-specific comes from
environment variables (or a local .env that is never committed). See docs/design.md §7.
"""

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="ASSEMBLER_", env_file=".env", extra="ignore")

    host: str = "127.0.0.1"
    port: int = 8000
    curriculum: Path = ROOT / "curriculum" / "stages.yaml"
    lessons_root: Path = ROOT
    web_dir: Path = ROOT / "web"

    # Backing stores; used from iteration 2 (Postgres) and 4 (Redis).
    database_url: str = "postgresql://assembler:assembler@localhost:5433/assembler"
    redis_url: str = "redis://localhost:6379/0"

    # Model providers; used from iteration 1.
    anthropic_api_key: str | None = None
    ollama_url: str = "http://localhost:11434"


def get_settings() -> Settings:
    return Settings()
