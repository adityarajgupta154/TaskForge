"""Unit tests for LLMClient caching, schema retries, cost logging, and budget cap."""

import pytest
from pydantic import BaseModel
from sqlmodel import Session, select

from app.config import Settings
from app.llm import (
    BudgetExceededError,
    FakeLLMClient,
    GeminiProvider,
    LLMClient,
    LLMValidationError,
    OpenAIProvider,
    build_provider,
)
from app.models import LLMCache, LLMCall, Repo, Run


class SampleIdea(BaseModel):
    title: str
    difficulty: int


def _seed_run(session: Session, budget_cap: float = 1.0) -> Run:
    repo = Repo(id="repo-1", name="shop-api", local_path="./tests/fixtures/shop-api")
    run = Run(id="run-1", repo_id="repo-1", budget_cap_usd=budget_cap)
    session.add(repo)
    session.add(run)
    session.commit()
    return run


def test_llm_client_retries_invalid_json_and_strips_fences(session: Session) -> None:
    """Invalid JSON triggers retry and fenced valid JSON succeeds."""
    fake = FakeLLMClient(
        responses=[
            "not valid json at all",
            '```json\n{"title": "Add discount codes", "difficulty": 3}\n```',
        ],
        default_cost_usd=0.02,
    )
    client = LLMClient(fake, session, Settings(_env_file=None))
    run = _seed_run(session)

    result = client.complete_json("Propose an idea", SampleIdea, run_id=run.id, stage="ideation")
    assert result.title == "Add discount codes"
    assert result.difficulty == 3
    assert len(fake.calls) == 2

    calls = session.exec(select(LLMCall).order_by(LLMCall.id)).all()
    assert len(calls) == 2
    assert calls[0].success is False
    assert calls[1].success is True
    assert calls[1].cost_usd == 0.02


def test_llm_client_raises_after_exhausting_retries(session: Session) -> None:
    """Raises LLMValidationError when all retries fail schema validation."""
    fake = FakeLLMClient(responses=["bad1", '{"title": "missing diff"}', "bad3"])
    client = LLMClient(fake, session, Settings(_env_file=None))

    with pytest.raises(LLMValidationError):
        client.complete_json("Bad output", SampleIdea, max_retries=2)
    assert len(fake.calls) == 3


def test_llm_client_prompt_hash_cache_hit(session: Session) -> None:
    """Identical prompts hit SQLite cache with zero extra provider call or cost."""
    fake = FakeLLMClient(
        responses=['{"title": "Rate limit", "difficulty": 4}'],
        default_cost_usd=0.05,
    )
    client = LLMClient(fake, session, Settings(_env_file=None))
    run = _seed_run(session, budget_cap=1.0)

    first = client.complete_json("Same prompt", SampleIdea, run_id=run.id)
    second = client.complete_json("Same prompt", SampleIdea, run_id=run.id)

    assert first == second
    assert len(fake.calls) == 1
    assert len(session.exec(select(LLMCache)).all()) == 1

    calls = session.exec(select(LLMCall).order_by(LLMCall.id)).all()
    assert len(calls) == 2
    assert calls[0].cache_hit is False
    assert calls[0].cost_usd == 0.05
    assert calls[1].cache_hit is True
    assert calls[1].cost_usd == 0.0

    refreshed_run = session.get(Run, run.id)
    assert refreshed_run is not None
    assert refreshed_run.total_cost_usd == 0.05


def test_llm_client_enforces_run_budget_cap(session: Session) -> None:
    """Hard budget cap blocks further provider calls once spend reaches cap."""
    fake = FakeLLMClient(
        responses=[
            '{"title": "Idea 1", "difficulty": 2}',
            '{"title": "Idea 2", "difficulty": 3}',
        ],
        default_cost_usd=0.05,
    )
    client = LLMClient(fake, session, Settings(_env_file=None))
    run = _seed_run(session, budget_cap=0.05)

    client.complete_json("Prompt 1", SampleIdea, run_id=run.id)
    with pytest.raises(BudgetExceededError):
        client.complete_json("Prompt 2", SampleIdea, run_id=run.id)


def test_build_provider_switches_by_config() -> None:
    """Provider factory returns the matching BaseLLMProvider implementation."""
    openai_p = build_provider(Settings(_env_file=None, llm_provider="openai", llm_api_key="k"))
    gemini_p = build_provider(Settings(_env_file=None, llm_provider="gemini", llm_api_key="k"))
    fake_p = build_provider(Settings(_env_file=None, llm_provider="fake"))

    assert isinstance(openai_p, OpenAIProvider)
    assert isinstance(gemini_p, GeminiProvider)
    assert isinstance(fake_p, FakeLLMClient)
