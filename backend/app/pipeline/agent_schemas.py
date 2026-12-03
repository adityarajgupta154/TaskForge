"""Pydantic input and output schemas for all TaskForge pipeline agents."""

from typing import Literal, Optional
from pydantic import BaseModel, Field


class IdeationInput(BaseModel):
    """Input payload for IdeationAgent."""

    repo_map: dict
    seed: int
    target_category: str
    target_module: str = ""
    target_difficulty: int = 3
    requirement_style: str = "feature_spec"
    test_style: str = "cli_runner"
    existing_titles: list[str] = Field(default_factory=list)
    existing_symbols: list[str] = Field(default_factory=list)


class FeatureIdea(BaseModel):
    """Structured feature proposal produced by IdeationAgent."""

    title: str
    category: str
    target_modules: list[str] = Field(min_length=1)
    estimated_difficulty: int = Field(ge=1, le=5)
    rationale: str
    summary: str
    requirement_style: str = "feature_spec"
    test_style: str = "cli_runner"
    proposed_symbols: list[str] = Field(default_factory=list)
    proposed_flags: list[str] = Field(default_factory=list)


class AcceptanceCriterion(BaseModel):
    """Single Given/When/Then acceptance criterion."""

    id: str  # e.g. AC-1
    given: str
    when: str
    then: str


class PinnedInterface(BaseModel):
    """Explicit public symbol, CLI option, parameter type, or API signature pinned in the spec."""

    kind: Literal["function", "class", "cli_option", "parameter_type", "route", "schema"]
    identifier: str
    signature_or_contract: str
    error_behavior: str = ""


class SpecWriterInput(BaseModel):
    """Input payload for SpecWriterAgent."""

    idea: FeatureIdea
    repo_map: dict
    relevant_files: dict[str, str] = Field(default_factory=dict)


class TaskSpec(BaseModel):
    """Structured specification produced by SpecWriterAgent."""

    title: str
    background: str
    user_story: str
    functional_requirements: list[str] = Field(min_length=1)
    acceptance_criteria: list[AcceptanceCriterion] = Field(min_length=1)
    edge_cases: list[str] = Field(default_factory=list)
    pinned_interfaces: list[PinnedInterface] = Field(min_length=1)
    out_of_scope: list[str] = Field(default_factory=list)
    new_abstraction_needed: bool = False


class FileEdit(BaseModel):
    """Single file modification emitted by ReferenceSolverAgent."""

    path: str
    action: Literal["write", "replace", "delete"] = "write"
    content: str = ""
    search: str = ""
    replace: str = ""


class SolverFileEdits(BaseModel):
    """Structured code changes returned by ReferenceSolverAgent."""

    reasoning: str
    files: list[FileEdit] = Field(min_length=1)


class TraceabilityEntry(BaseModel):
    """Maps an acceptance criterion ID to one or more pytest function names."""

    criterion_id: str
    test_names: list[str] = Field(min_length=1)


class GeneratedTestSuite(BaseModel):
    """Hidden tests and AC traceability matrix returned by TestWriterAgent."""

    test_file_path: str = "tests/test_generated_feature.py"
    test_code: str
    traceability: list[TraceabilityEntry] = Field(min_length=1)
