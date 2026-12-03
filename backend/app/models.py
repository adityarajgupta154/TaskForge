"""SQLModel database models for TaskForge."""

from datetime import datetime, timezone
from typing import Optional
from sqlmodel import Field, SQLModel


def utcnow() -> datetime:
    """Return timezone-aware UTC timestamp."""
    return datetime.now(timezone.utc)


class Repo(SQLModel, table=True):
    """Target code repository registered with TaskForge."""

    id: str = Field(primary_key=True)
    name: str = Field(index=True)
    source_type: str = Field(default="sample")  # sample | github | zip
    source_uri: str = Field(default="")
    local_path: str = Field(default="")
    base_commit: str = Field(default="")
    language: str = Field(default="python")
    framework: str = Field(default="fastapi")
    test_command: str = Field(default="pytest")
    baseline_status: str = Field(default="pending")  # pending | passed | failed | error
    baseline_test_count: int = Field(default=0)
    baseline_output: str = Field(default="")
    repo_map_json: str = Field(default="{}")
    loc_count: int = Field(default=0)
    created_at: datetime = Field(default_factory=utcnow)


class Run(SQLModel, table=True):
    """Batch task-generation run."""

    id: str = Field(primary_key=True)
    repo_id: str = Field(foreign_key="repo.id", index=True)
    seed: int = Field(default=42)
    target_count: int = Field(default=5)
    difficulty_min: int = Field(default=1)
    difficulty_max: int = Field(default=5)
    categories_json: str = Field(default="[]")
    planner_mode: str = Field(default="coverage")
    concurrency: int = Field(default=2)
    run_soft_gates: bool = Field(default=False)
    is_cancelled: bool = Field(default=False)
    status: str = Field(default="queued")  # queued | running | completed | failed | cancelled
    budget_cap_usd: float = Field(default=2.0)
    total_cost_usd: float = Field(default=0.0)
    total_tokens: int = Field(default=0)
    started_at: Optional[datetime] = Field(default=None)
    finished_at: Optional[datetime] = Field(default=None)
    created_at: datetime = Field(default_factory=utcnow)


class Task(SQLModel, table=True):
    """Generated coding benchmark task."""

    id: str = Field(primary_key=True)
    run_id: Optional[str] = Field(default=None, foreign_key="run.id", index=True)
    repo_id: str = Field(foreign_key="repo.id", index=True)
    base_commit: str = Field(default="")
    title: str = Field(default="")
    feature_category: str = Field(default="new_feature", index=True)
    difficulty: int = Field(default=1, index=True)
    requirement_style: str = Field(default="user_story")
    test_style: str = Field(default="api")
    estimated_files_touched: int = Field(default=1)
    languages_json: str = Field(default='["python"]')
    seed: int = Field(default=42)
    generator_model: str = Field(default="")
    pipeline_stage: str = Field(default="queued")
    pipeline_state: str = Field(default="running")  # running | repairing | completed | failed
    curation_status: str = Field(default="draft", index=True)  # draft | validated | rejected | needs_review | published
    rejection_reason: str = Field(default="")
    metrics_json: str = Field(default="{}")
    quality_score: float = Field(default=0.0)
    similarity_max: float = Field(default=0.0)
    nearest_task_id: Optional[str] = Field(default=None)
    is_demo: bool = Field(default=False, index=True)
    package_dir: str = Field(default="")
    duration_sec: float = Field(default=0.0)
    created_at: datetime = Field(default_factory=utcnow)


class GateResult(SQLModel, table=True):
    """Individual hard or soft validation gate outcome for a task."""

    id: Optional[int] = Field(default=None, primary_key=True)
    task_id: str = Field(foreign_key="task.id", index=True)
    gate_code: str = Field(index=True)  # H1..H8, S1..S6
    gate_type: str = Field(default="hard")  # hard | soft
    passed: bool = Field(default=False)
    score: Optional[float] = Field(default=None)
    details_json: str = Field(default="{}")
    log_excerpt: str = Field(default="")
    created_at: datetime = Field(default_factory=utcnow)


class Attempt(SQLModel, table=True):
    """Attempt and repair-loop history entry for a task."""

    id: Optional[int] = Field(default=None, primary_key=True)
    task_id: str = Field(foreign_key="task.id", index=True)
    attempt_number: int = Field(default=0)
    failed_stage: str = Field(default="")
    repair_target: str = Field(default="")  # solver | tests | spec
    error_summary: str = Field(default="")
    duration_sec: float = Field(default=0.0)
    cost_usd: float = Field(default=0.0)
    created_at: datetime = Field(default_factory=utcnow)


class LLMCall(SQLModel, table=True):
    """Token, cost, and outcome log for every LLM call (including cache hits)."""

    id: Optional[int] = Field(default=None, primary_key=True)
    run_id: Optional[str] = Field(default=None, foreign_key="run.id", index=True)
    task_id: Optional[str] = Field(default=None, foreign_key="task.id", index=True)
    stage: str = Field(default="general")
    provider: str = Field(default="")
    model: str = Field(default="")
    seed: Optional[int] = Field(default=None)
    prompt_hash: str = Field(index=True)
    prompt_preview: str = Field(default="")
    response_text: str = Field(default="")
    input_tokens: int = Field(default=0)
    output_tokens: int = Field(default=0)
    cost_usd: float = Field(default=0.0)
    cache_hit: bool = Field(default=False)
    success: bool = Field(default=True)
    error_message: str = Field(default="")
    created_at: datetime = Field(default_factory=utcnow)


class LLMCache(SQLModel, table=True):
    """Deterministic prompt-hash response cache."""

    prompt_hash: str = Field(primary_key=True)
    provider: str = Field(default="")
    model: str = Field(default="")
    temperature: float = Field(default=0.2)
    response_text: str = Field(default="")
    input_tokens: int = Field(default=0)
    output_tokens: int = Field(default=0)
    cost_usd: float = Field(default=0.0)
    created_at: datetime = Field(default_factory=utcnow)


class RunLog(SQLModel, table=True):
    """Persisted pipeline log and event entry for SSE streaming and run replay."""

    id: Optional[int] = Field(default=None, primary_key=True)
    run_id: str = Field(foreign_key="run.id", index=True)
    task_id: Optional[str] = Field(default=None, index=True)
    level: str = Field(default="info")  # info | warn | error
    event_type: str = Field(default="log")  # stage_change | log | gate_result | repair_attempt | counters | done
    stage: str = Field(default="")
    message: str = Field(default="")
    payload_json: str = Field(default="{}")
    created_at: datetime = Field(default_factory=utcnow)


class ArenaRun(SQLModel, table=True):
    """Solver Arena evaluation run (AI model or pasted diff graded against hidden tests)."""

    id: str = Field(primary_key=True)
    task_id: str = Field(foreign_key="task.id", index=True)
    repo_id: str = Field(foreign_key="repo.id", index=True)
    model: str = Field(index=True)
    mode: str = Field(default="model")  # model | pasted_diff
    k_attempts: int = Field(default=1)
    passes_count: int = Field(default=0)
    passed: bool = Field(default=False)
    pass_at_1: float = Field(default=0.0)
    pass_at_k: float = Field(default=0.0)
    duration_sec: float = Field(default=0.0)
    input_tokens: int = Field(default=0)
    output_tokens: int = Field(default=0)
    cost_usd: float = Field(default=0.0)
    patch_text: str = Field(default="")
    steps_json: str = Field(default="[]")
    test_results_json: str = Field(default="{}")
    error_message: str = Field(default="")
    created_at: datetime = Field(default_factory=utcnow)
