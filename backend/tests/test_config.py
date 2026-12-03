"""Unit tests for Settings configuration loading."""

from app.config import Settings


def test_settings_defaults() -> None:
    """Settings exposes expected default values."""
    cfg = Settings(_env_file=None)
    assert cfg.llm_provider == "openai"
    assert cfg.run_budget_cap_usd == 2.0
    assert cfg.sandbox_timeout_sec == 60
    assert cfg.flakiness_runs == 5


def test_settings_env_override(monkeypatch) -> None:
    """Environment variables override default Settings values."""
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.setenv("LLM_MODEL", "gemini-2.5-flash")
    monkeypatch.setenv("RUN_BUDGET_CAP_USD", "3.5")
    monkeypatch.setenv("FLAKINESS_RUNS", "7")

    cfg = Settings(_env_file=None)
    assert cfg.llm_provider == "gemini"
    assert cfg.llm_model == "gemini-2.5-flash"
    assert cfg.run_budget_cap_usd == 3.5
    assert cfg.flakiness_runs == 7
