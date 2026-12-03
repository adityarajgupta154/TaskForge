"""Pydantic schemas for repository ingestion, repo map, and API responses."""

from datetime import datetime
from typing import Any, Literal, Optional
from pydantic import BaseModel, Field


class FunctionSig(BaseModel):
    """Function or method signature extracted from source AST."""

    name: str
    signature: str
    lineno: int
    is_async: bool = False
    docstring: str = ""


class ClassInfo(BaseModel):
    """Class definition extracted from source AST."""

    name: str
    bases: list[str] = Field(default_factory=list)
    lineno: int
    docstring: str = ""
    methods: list[FunctionSig] = Field(default_factory=list)


class RouteInfo(BaseModel):
    """HTTP API route detected in a module."""

    method: str
    path: str
    handler: str
    module: str
    lineno: int


class DataModelInfo(BaseModel):
    """Detected Pydantic, SQLModel, or dataclass schema."""

    name: str
    kind: str  # pydantic | sqlmodel | dataclass
    module: str
    fields: list[str] = Field(default_factory=list)


class ModuleInfo(BaseModel):
    """Analyzed summary of a single source module."""

    module: str
    path: str
    loc: int
    docstring: str = ""
    imports: list[str] = Field(default_factory=list)
    classes: list[ClassInfo] = Field(default_factory=list)
    functions: list[FunctionSig] = Field(default_factory=list)
    coverage_pct: Optional[float] = None


class DependencyEdge(BaseModel):
    """Internal import edge between two modules."""

    source: str
    target: str


class RepoMap(BaseModel):
    """Compact structured representation of a repository."""

    repo_name: str
    language: str
    framework: str
    total_files: int
    total_loc: int
    file_tree: list[str] = Field(default_factory=list)
    modules: list[ModuleInfo] = Field(default_factory=list)
    routes: list[RouteInfo] = Field(default_factory=list)
    data_models: list[DataModelInfo] = Field(default_factory=list)
    dependency_graph: list[DependencyEdge] = Field(default_factory=list)
    test_coverage: dict[str, Optional[float]] = Field(default_factory=dict)


class RepoCreateRequest(BaseModel):
    """Request payload to ingest a repository."""

    name: Optional[str] = None
    source_type: Literal["sample", "github", "zip"] = "sample"
    source_uri: str = Field(description="Sample folder name/path, GitHub URL, or local zip path")
    language: Optional[str] = None
    framework: Optional[str] = None
    test_command: Optional[str] = None
    run_baseline: bool = True


class RepoResponse(BaseModel):
    """Public repository summary returned by /repos endpoints."""

    id: str
    name: str
    source_type: str
    source_uri: str
    local_path: str
    base_commit: str
    language: str
    framework: str
    test_command: str
    baseline_status: str
    baseline_test_count: int
    baseline_output: str
    loc_count: int
    created_at: datetime


class RepoMapResponse(BaseModel):
    """Repository map response (optionally budget-trimmed)."""

    repo_id: str
    estimated_tokens: int
    trimmed: bool = False
    repo_map: dict[str, Any]


class RunCreateRequest(BaseModel):
    """Request payload to launch a batch generation run."""

    repo_id: str
    count: int = Field(default=5, ge=1, le=20)
    seed: int = Field(default=42)
    difficulty_min: int = Field(default=1, ge=1, le=5)
    difficulty_max: int = Field(default=5, ge=1, le=5)
    categories: Optional[list[str]] = None
    concurrency: int = Field(default=2, ge=1, le=8)
    planner_mode: Literal["coverage", "seeded"] = "coverage"
    run_soft_gates: bool = False


class RunResponse(BaseModel):
    """Serialized generation run summary with live task counters."""

    id: str
    repo_id: str
    seed: int
    target_count: int
    difficulty_min: int
    difficulty_max: int
    categories: list[str]
    planner_mode: str
    concurrency: int
    status: str
    budget_cap_usd: float
    total_cost_usd: float
    total_tokens: int
    counters: dict[str, int] = Field(default_factory=dict)
    started_at: Optional[datetime] = None
    finished_at: Optional[datetime] = None
    created_at: datetime


class TaskSummaryResponse(BaseModel):
    """Compact task record for library listings."""

    id: str
    run_id: Optional[str] = None
    repo_id: str
    title: str
    feature_category: str
    difficulty: int
    curation_status: str
    pipeline_stage: str
    pipeline_state: str
    quality_score: float
    estimated_files_touched: int
    similarity_max: float
    is_demo: bool
    metrics: dict[str, Any] = Field(default_factory=dict)
    gates: dict[str, bool] = Field(default_factory=dict)
    created_at: datetime


class TaskDetailResponse(TaskSummaryResponse):
    """Full task inspection payload."""

    base_commit: str
    seed: int
    generator_model: str
    rejection_reason: str
    nearest_task_id: Optional[str] = None
    package_dir: str
    duration_sec: float
    requirements_md: str
    reference_patch: str
    hidden_tests: dict[str, str] = Field(default_factory=dict)
    traceability_matrix: dict[str, Any] = Field(default_factory=dict)
    validation_report: dict[str, Any] = Field(default_factory=dict)
    gate_results: list[dict[str, Any]] = Field(default_factory=list)
    attempts: list[dict[str, Any]] = Field(default_factory=list)


class TaskPatchRequest(BaseModel):
    """Update curation status or requirements.md for a task."""

    curation_status: Optional[Literal["draft", "validated", "rejected", "needs_review", "published"]] = None
    requirements_md: Optional[str] = None


class BatchZipRequest(BaseModel):
    """Request filters for batch ZIP export."""

    task_ids: Optional[list[str]] = None
    repo_id: Optional[str] = None
    status: Optional[str] = None


class SettingsResponse(BaseModel):
    """Masked runtime configuration."""

    llm_provider: str
    llm_api_key_masked: str
    llm_base_url: str
    llm_model: str
    llm_fast_model: str
    llm_strong_model: str
    run_budget_cap_usd: float
    sandbox_timeout_sec: int
    sandbox_memory_limit: str
    sandbox_cpu_limit: float
    flakiness_runs: int
    similarity_threshold: float
    mutation_target_pct: float
    coverage_target_pct: float
    min_quality_score: float
    calibration_k: int
    pipeline_concurrency: int


class SettingsUpdateRequest(BaseModel):
    """Partial runtime settings update."""

    llm_provider: Optional[str] = None
    llm_api_key: Optional[str] = None
    llm_base_url: Optional[str] = None
    llm_model: Optional[str] = None
    llm_fast_model: Optional[str] = None
    llm_strong_model: Optional[str] = None
    run_budget_cap_usd: Optional[float] = Field(default=None, ge=0.0)
    flakiness_runs: Optional[int] = Field(default=None, ge=1)
    similarity_threshold: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    mutation_target_pct: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    coverage_target_pct: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    min_quality_score: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    pipeline_concurrency: Optional[int] = Field(default=None, ge=1, le=8)
