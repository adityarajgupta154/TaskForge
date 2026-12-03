"""Application settings loaded from environment variables."""

from functools import lru_cache
from pathlib import Path
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Typed runtime configuration for TaskForge."""

    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # LLM configuration
    llm_provider: str = Field(default="openai", description="Active LLM provider: openai, gemini, or fake")
    llm_api_key: str = Field(default="", description="API key for the active LLM provider")
    llm_base_url: str = Field(default="", description="Optional base URL override for OpenAI-compatible endpoints")
    llm_model: str = Field(default="gpt-4o-mini", description="Default model identifier")
    llm_fast_model: str = Field(default="gpt-4o-mini", description="Fast/cheap model identifier")
    llm_strong_model: str = Field(default="gpt-4o", description="Strong reasoning model identifier")

    # Cost control
    run_budget_cap_usd: float = Field(default=2.0, ge=0.0, description="Hard USD cap per generation run")

    # Sandbox limits
    sandbox_timeout_sec: int = Field(default=60, ge=1, description="Timeout per sandbox command in seconds")
    sandbox_memory_limit: str = Field(default="512m", description="Docker container memory limit")
    sandbox_cpu_limit: float = Field(default=1.0, gt=0.0, description="Docker container CPU limit")
    flakiness_runs: int = Field(default=5, ge=1, description="Number of repeated validation runs for H5")
    similarity_threshold: float = Field(default=0.82, ge=0.0, le=1.0, description="Duplicate task rejection threshold")
    mutation_target_pct: float = Field(default=70.0, ge=0.0, le=100.0, description="Target S1 mutation score %")
    coverage_target_pct: float = Field(default=90.0, ge=0.0, le=100.0, description="Target S2 changed-line coverage %")
    min_quality_score: float = Field(default=60.0, ge=0.0, le=100.0, description="Minimum 0-100 quality score for auto-validation")
    max_mutants: int = Field(default=6, ge=1, description="Max AST mutants evaluated per task for S1")
    calibration_k: int = Field(default=2, ge=1, description="Attempts k for S4 solvability calibration")
    calibration_model: str = Field(default="", description="Optional baseline model override for S4 calibration")
    pipeline_concurrency: int = Field(default=2, ge=1, le=8, description="Max parallel tasks per generation run")
    cors_origins: list[str] = Field(
        default_factory=lambda: ["http://localhost:3000", "http://127.0.0.1:3000"],
        description="Allowed frontend CORS origins",
    )

    # Persistence & logging
    database_url: str = Field(default="sqlite:///./data/taskforge.db", description="SQLAlchemy/SQLModel DB URL")
    log_level: str = Field(default="INFO", description="Root logging level")
    tasks_dir: Path = Field(default=Path("./tasks"), description="Directory storing generated task packages")
    sample_repos_dir: Path = Field(default=Path("./tests/fixtures"), description="Internal unit-test fixture repos only")


@lru_cache
def get_settings() -> Settings:
    """Return cached Settings instance."""
    return Settings()
