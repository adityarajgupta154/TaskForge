"""Tests for core task-generation pipeline, repair loop, and CLI."""

import json
import os
import shutil
from pathlib import Path

import pytest
from sqlmodel import Session, select

from app.config import Settings
from app.llm import FakeLLMClient, LLMClient
from app.models import Attempt, GateResult, LLMCall, Repo
from app.pipeline.agent_schemas import (
    AcceptanceCriterion,
    FeatureIdea,
    FileEdit,
    GeneratedTestSuite,
    PinnedInterface,
    SolverFileEdits,
    TaskSpec,
    TraceabilityEntry,
)
from app.pipeline.agents import build_patch_from_edits, check_spec_test_traceability
from app.pipeline.ingestion import ingest_repository
from app.pipeline.orchestrator import PipelineOrchestrator
from app.pipeline.taxonomy import FEATURE_TAXONOMY, compute_difficulty
from app.sandbox.base import BaseSandboxRunner, SandboxConfig, SandboxResult
from app.schemas import RepoCreateRequest

_SHOP_API_DIR = Path(__file__).resolve().parent / "fixtures" / "shop-api"

_PASS_XML = b"""<?xml version="1.0" encoding="utf-8"?>
<testsuite name="pytest" tests="2" failures="0" errors="0" time="0.10">
  <testcase classname="tests.test_feat" name="test_ac1" time="0.05" />
  <testcase classname="tests.test_feat" name="test_ac2" time="0.05" />
</testsuite>"""

_FAIL_XML = b"""<?xml version="1.0" encoding="utf-8"?>
<testsuite name="pytest" tests="2" failures="1" errors="0" time="0.10">
  <testcase classname="tests.test_feat" name="test_ac1" time="0.05">
    <failure message="assert 404 == 200">AssertionError: assert 404 == 200</failure>
  </testcase>
  <testcase classname="tests.test_feat" name="test_ac2" time="0.05" />
</testsuite>"""


class _PipelineSandboxRunner(BaseSandboxRunner):
    """Simulates isolated sandbox execution, failing H3 when patch has '# BROKEN_MARKER'."""

    def run(
        self,
        workspace_dir: Path,
        command: str,
        *,
        config: SandboxConfig | None = None,
        extra_files: dict[str, bytes] | None = None,
        collect_paths: list[str] | None = None,
    ) -> SandboxResult:
        cfg = config or SandboxConfig()
        extra = extra_files or {}
        patch_text = extra.get("reference_solution.patch", b"").decode("utf-8", errors="ignore")

        if "git apply --check" in command:
            return SandboxResult(command=command, stdout="ok", stderr="", exit_code=0, duration_sec=0.02)
        if "os.getuid()" in command:
            return SandboxResult(
                command=command,
                stdout=f"uid=10001 tz=UTC seed={cfg.random_seed}\n",
                stderr="",
                exit_code=0,
                duration_sec=0.01,
            )
        # H2: hidden tests fail cleanly on unpatched base
        if "tests_hidden" in command and "git apply reference_solution.patch" not in command:
            return SandboxResult(
                command=command,
                stdout="",
                stderr="",
                exit_code=1,
                duration_sec=0.05,
                collected_files={"/tmp/junit.xml": _FAIL_XML},
            )
        # H3 / H5: fail when patch carries the simulated bug marker
        if "tests_hidden" in command and "BROKEN_MARKER" in patch_text:
            return SandboxResult(
                command=command,
                stdout="FAILED test_ac1 - AssertionError: expected 200 got 400",
                stderr="",
                exit_code=1,
                duration_sec=0.05,
                collected_files={"/tmp/junit.xml": _FAIL_XML},
            )
        return SandboxResult(
            command=command,
            stdout="2 passed",
            stderr="",
            exit_code=0,
            duration_sec=0.05,
            collected_files={"/tmp/junit.xml": _PASS_XML},
        )


def test_taxonomy_and_difficulty_rubric() -> None:
    """Feature taxonomy contains all 8 non-bug-fix categories and rubric bounds 1..5."""
    assert len(FEATURE_TAXONOMY) == 8
    assert all(c.id != "bug_fix" for c in FEATURE_TAXONOMY)
    easy = compute_difficulty(lines_changed=10, files_touched=1, distinct_modules=1, new_abstraction=False, edge_cases_count=1)
    hard = compute_difficulty(lines_changed=160, files_touched=6, distinct_modules=3, new_abstraction=True, edge_cases_count=5)
    assert easy == 1
    assert hard == 5


def test_h7_traceability_validation() -> None:
    """Traceability passes when all ACs and tests map 1:1 and rejects missing ACs."""
    spec = TaskSpec(
        title="Test",
        background="bg",
        user_story="story",
        functional_requirements=["req"],
        acceptance_criteria=[
            AcceptanceCriterion(id="AC-1", given="g1", when="w1", then="t1"),
            AcceptanceCriterion(id="AC-2", given="g2", when="w2", then="t2"),
        ],
        pinned_interfaces=[PinnedInterface(kind="route", identifier="GET /x", signature_or_contract="-> 200")],
    )
    good_suite = GeneratedTestSuite(
        test_code="def test_ac1():\n    pass\n\ndef test_ac2():\n    pass\n",
        traceability=[
            TraceabilityEntry(criterion_id="AC-1", test_names=["test_ac1"]),
            TraceabilityEntry(criterion_id="AC-2", test_names=["test_ac2"]),
        ],
    )
    ok, _ = check_spec_test_traceability(spec, good_suite)
    assert ok is True

    missing_ac_suite = GeneratedTestSuite(
        test_code="def test_ac1():\n    pass\n",
        traceability=[TraceabilityEntry(criterion_id="AC-1", test_names=["test_ac1"])],
    )
    ok_bad, reason = check_spec_test_traceability(spec, missing_ac_suite)
    assert ok_bad is False
    assert "AC-2" in reason


def test_build_patch_from_edits_rejects_traversal() -> None:
    """build_patch_from_edits rejects paths escaping the repository root."""
    bad = SolverFileEdits(reasoning="bad", files=[FileEdit(path="../evil.py", content="x=1")])
    with pytest.raises(ValueError, match="Unsafe solver edit path"):
        build_patch_from_edits(_SHOP_API_DIR, bad)


def test_pipeline_generates_3_tasks_with_repair_loop(session: Session, tmp_path: Path) -> None:
    """Batch run on shop-api creates 3 task folders, repairs 1, rejects 1, validates 2/3."""
    repo = ingest_repository(
        session,
        RepoCreateRequest(source_type="sample", source_uri="shop-api", run_baseline=False),
        runner=_PipelineSandboxRunner(),
    )

    # Track calls per task sequence:
    # Task 1: Idea -> Spec -> Solver(good) -> Tests -> PASS all gates
    # Task 2: Idea -> Spec -> Solver(BROKEN_MARKER) -> Tests -> FAIL H3 -> Repair Solver(good) -> PASS
    # Task 3: Idea -> Spec -> Solver(BROKEN_MARKER) -> Tests -> FAIL H3 -> Repair 1(BROKEN) -> Repair 2(BROKEN) -> REJECTED
    solver_attempt_counter = {"count": 0}
    test_writer_prompts: list[str] = []

    def _responder(prompt: str) -> str:
        if "Return ONLY valid JSON matching the FeatureIdea schema" in prompt:
            return FeatureIdea(
                title=f"Feature {len(test_writer_prompts) + 1}",
                category="new_feature",
                target_modules=["app/services/pricing.py"],
                estimated_difficulty=3,
                rationale="Fits shop-api pricing module.",
                summary="Adds deterministic capability.",
            ).model_dump_json()

        if "Return ONLY valid JSON matching the TaskSpec schema" in prompt:
            return TaskSpec(
                title=f"Shop Feature {len(test_writer_prompts) + 1}",
                background="Background",
                user_story="As a shopper, I want a new capability.",
                functional_requirements=["Add pricing endpoint"],
                acceptance_criteria=[
                    AcceptanceCriterion(id="AC-1", given="valid input", when="calling endpoint", then="returns 200"),
                ],
                edge_cases=["Empty cart"],
                pinned_interfaces=[
                    PinnedInterface(kind="route", identifier="GET /health", signature_or_contract="-> {status}")
                ],
                out_of_scope=["Admin UI"],
            ).model_dump_json()

        if "Return ONLY valid JSON matching the SolverFileEdits schema" in prompt:
            solver_attempt_counter["count"] += 1
            idx = solver_attempt_counter["count"]
            # Call 1 (Task 1): good; Call 2 (Task 2 initial): broken; Call 3 (Task 2 repair): good;
            # Calls 4,5,6 (Task 3 initial + 2 repairs): always broken.
            is_broken = idx in (2, 4, 5, 6)
            marker = "# BROKEN_MARKER\n" if is_broken else "# CLEAN_SECRET_SOLVER_IMPL\n"
            return SolverFileEdits(
                reasoning="Modify config.py cleanly.",
                files=[
                    FileEdit(
                        path="app/config.py",
                        content=f'"""Static configuration constants for Shop API."""\n{marker}FLAG = {idx}\n',
                    )
                ],
            ).model_dump_json()

        if "Return ONLY valid JSON matching the GeneratedTestSuite schema" in prompt:
            test_writer_prompts.append(prompt)
            return GeneratedTestSuite(
                test_file_path="tests/test_generated_feature.py",
                test_code="def test_ac1(client):\n    assert client.get('/health').status_code == 200\n",
                traceability=[TraceabilityEntry(criterion_id="AC-1", test_names=["test_ac1"])],
            ).model_dump_json()

        raise AssertionError(f"Unexpected prompt: {prompt[:120]}")

    fake = FakeLLMClient(responder=_responder, default_cost_usd=0.01)
    settings = Settings(_env_file=None, llm_provider="fake", flakiness_runs=3, tasks_dir=tmp_path)
    llm = LLMClient(fake, session, settings)
    orchestrator = PipelineOrchestrator(
        session=session,
        llm=llm,
        sandbox=_PipelineSandboxRunner(),
        settings=settings,
        max_repair_retries=2,
    )

    run, tasks = orchestrator.generate_batch(repo, count=3, seed=42, flakiness_runs=3, tasks_root=tmp_path, deduplicate=False, run_soft_gates=False)
    assert run.status == "completed"
    assert len(tasks) == 3

    statuses = [t.curation_status for t in tasks]
    assert statuses == ["validated", "validated", "rejected"]

    # Verify folder contents on disk for all 3 tasks
    for task in tasks:
        pkg = Path(task.package_dir)
        assert (pkg / "task.json").is_file()
        assert (pkg / "requirements.md").is_file()
        assert (pkg / "reference_solution.patch").is_file()
        assert (pkg / "validation_report.json").is_file()
        assert (pkg / "run.sh").is_file()
        assert not (pkg / "repo_base" / "docs" / "KNOWN_ISSUES.md").exists()

    # Verify role separation: TestWriter NEVER saw solver code marker
    assert all("CLEAN_SECRET_SOLVER_IMPL" not in p and "BROKEN_MARKER" not in p for p in test_writer_prompts)

    # Verify repair attempt history & gate results stored in DB
    task2_attempts = session.exec(select(Attempt).where(Attempt.task_id == tasks[1].id)).all()
    assert len(task2_attempts) == 1
    assert task2_attempts[0].failed_stage == "H3"
    assert task2_attempts[0].repair_target == "solver"

    task3_attempts = session.exec(select(Attempt).where(Attempt.task_id == tasks[2].id)).all()
    assert len(task3_attempts) == 3  # attempt 0 + 2 repair retries

    gate_rows = session.exec(select(GateResult).where(GateResult.task_id == tasks[0].id)).all()
    assert {g.gate_code for g in gate_rows} == {"H1", "H8", "H2", "H3", "H4", "H5", "H6", "H7"}

    llm_calls = session.exec(select(LLMCall).where(LLMCall.run_id == run.id)).all()
    assert len(llm_calls) > 0


@pytest.mark.e2e
def test_real_e2e_cli_smoke(tmp_path: Path) -> None:
    """Real end-to-end smoke test (skipped unless LLM_API_KEY and Docker are available)."""
    api_key = os.getenv("LLM_API_KEY", "")
    if not api_key or api_key == "your-api-key-here" or shutil.which("docker") is None:
        pytest.skip("Requires real LLM_API_KEY and running Docker daemon.")

    from app.pipeline.__main__ import main

    exit_code = main(["generate", "--repo", "shop-api", "--count", "1", "--seed", "42", "--out-dir", str(tmp_path)])
    assert exit_code == 0
