"""Unit and integration tests for soft gates (S1-S6), H7 matrix, and QualityScorer."""

import json
from pathlib import Path

from sqlmodel import Session, select

from app.config import Settings
from app.llm import FakeLLMClient, LLMClient
from app.models import GateResult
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
from app.pipeline.agents import build_patch_from_edits, build_traceability_matrix
from app.pipeline.ingestion import ingest_repository
from app.pipeline.orchestrator import PipelineOrchestrator
from app.sandbox.base import BaseSandboxRunner, SandboxConfig, SandboxResult
from app.schemas import RepoCreateRequest
from app.validation.gates import GateOutcome, TaskContext
from app.validation.quality_gates import (
    ClarityDiagnosis,
    WrongImplementation,
    WrongSolutionsBatch,
    generate_ast_mutants,
    parse_changed_lines_from_patch,
    run_s1_mutation,
    run_s2_coverage,
    run_s3_spec_clarity,
    run_s4_solvability_calibration,
    run_s5_antileak,
    run_s6_wrong_solutions,
)
from app.validation.scorer import QualityScorer

_SHOP_API_DIR = Path(__file__).resolve().parents[2] / "sample_repos" / "shop-api"


class _QualitySandboxRunner(BaseSandboxRunner):
    """Sandbox simulator supporting H1-H8, S1 mutants, S2 coverage, S3/S4/S6 checks."""

    _PASS_XML = b'<?xml version="1.0" encoding="utf-8"?><testsuite name="pytest" tests="2" failures="0" errors="0" time="0.1"><testcase classname="t" name="test_ac1" time="0.05"/><testcase classname="t" name="test_ac2" time="0.05"/></testsuite>'
    _FAIL_XML = b'<?xml version="1.0" encoding="utf-8"?><testsuite name="pytest" tests="2" failures="1" errors="0" time="0.1"><testcase classname="t" name="test_ac1" time="0.05"><failure message="assert 404 == 200">fail</failure></testcase><testcase classname="t" name="test_ac2" time="0.05"/></testsuite>'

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
        patch = extra.get("reference_solution.patch", b"").decode("utf-8", errors="ignore")

        if "git apply --check" in command:
            return SandboxResult(command=command, stdout="ok", stderr="", exit_code=0, duration_sec=0.01)
        if "os.getuid()" in command:
            return SandboxResult(command=command, stdout=f"uid=10001 tz=UTC seed={cfg.random_seed}\n", stderr="", exit_code=0, duration_sec=0.01)
        if "--cov-report=json:/tmp/coverage.json" in command:
            changed = parse_changed_lines_from_patch(patch)
            files_cov = {}
            for rel, lines in changed.items():
                sorted_l = sorted(lines)
                files_cov[rel] = {"executed_lines": sorted_l, "missing_lines": []}
            return SandboxResult(
                command=command,
                stdout="2 passed",
                stderr="",
                exit_code=0,
                duration_sec=0.02,
                collected_files={"/tmp/coverage.json": json.dumps({"files": files_cov, "totals": {"percent_covered": 100.0}}).encode("utf-8")},
            )
        if "tests_hidden" in command and "git apply reference_solution.patch" not in command:
            return SandboxResult(command=command, stdout="", stderr="", exit_code=1, duration_sec=0.02, collected_files={"/tmp/junit.xml": self._FAIL_XML})
        if "WRONG_IMPL" in patch or "HARD_FAIL" in patch:
            return SandboxResult(command=command, stdout="FAILED", stderr="", exit_code=1, duration_sec=0.02, collected_files={"/tmp/junit.xml": self._FAIL_XML})
        # Detect mutated operator/constant from S1 AST mutator
        if ("s1_helper.py" in patch or "s1_rule.py" in patch) and "return amount >= 10 and True" not in patch:
            return SandboxResult(command=command, stdout="FAILED mutant", stderr="", exit_code=1, duration_sec=0.02, collected_files={"/tmp/junit.xml": self._FAIL_XML})
        return SandboxResult(command=command, stdout="2 passed", stderr="", exit_code=0, duration_sec=0.02, collected_files={"/tmp/junit.xml": self._PASS_XML})


def test_s1_ast_mutator_and_mutation_score(tmp_path: Path) -> None:
    """S1 mutates changed Python lines, kills mutants via sandbox, and computes score."""
    edits = SolverFileEdits(
        reasoning="add threshold helper",
        files=[
            FileEdit(
                path="app/services/s1_helper.py",
                content="def is_eligible(amount: int) -> bool:\n    return amount >= 10 and True\n",
            )
        ],
    )
    patch_text, _, _ = build_patch_from_edits(_SHOP_API_DIR, edits)
    mutants = generate_ast_mutants(_SHOP_API_DIR, patch_text, max_mutants=4)
    assert len(mutants) >= 2

    ctx = TaskContext(
        task_dir=tmp_path,
        repo_base_dir=_SHOP_API_DIR,
        patch_bytes=patch_text.encode("utf-8"),
        hidden_tests={"tests_hidden/test_x.py": b"def test_ok(): pass\n"},
    )
    outcome, score = run_s1_mutation(_QualitySandboxRunner(), ctx, max_mutants=4, target_pct=70.0)
    assert outcome.passed is True
    assert score >= 70.0


def test_s2_coverage_of_changed_lines(tmp_path: Path) -> None:
    """S2 computes changed-line coverage from sandbox coverage.json."""
    edits = SolverFileEdits(
        reasoning="add helper",
        files=[FileEdit(path="app/services/s2_helper.py", content="def f(x: int) -> int:\n    return x + 1\n")],
    )
    patch_text, _, _ = build_patch_from_edits(_SHOP_API_DIR, edits)
    ctx = TaskContext(
        task_dir=tmp_path,
        repo_base_dir=_SHOP_API_DIR,
        patch_bytes=patch_text.encode("utf-8"),
        hidden_tests={"tests_hidden/test_x.py": b"def test_ok(): pass\n"},
    )
    outcome, cov = run_s2_coverage(_QualitySandboxRunner(), ctx, target_pct=90.0)
    assert outcome.passed is True
    assert cov == 100.0


def test_s6_wrong_solutions_rejected(session: Session, tmp_path: Path) -> None:
    """S6 generates 3 deliberately wrong implementations and verifies tests reject all 3."""
    wrong_batch = WrongSolutionsBatch(
        implementations=[
            WrongImplementation(kind="ignore_edge_case", edits=SolverFileEdits(reasoning="1", files=[FileEdit(path="app/config.py", content="# WRONG_IMPL 1\n")])),
            WrongImplementation(kind="off_by_one", edits=SolverFileEdits(reasoning="2", files=[FileEdit(path="app/config.py", content="# WRONG_IMPL 2\n")])),
            WrongImplementation(kind="missing_validation", edits=SolverFileEdits(reasoning="3", files=[FileEdit(path="app/config.py", content="# WRONG_IMPL 3\n")])),
        ]
    ).model_dump_json()

    llm = LLMClient(FakeLLMClient(responses=[wrong_batch]), session, Settings(_env_file=None))
    ctx = TaskContext(
        task_dir=tmp_path,
        repo_base_dir=_SHOP_API_DIR,
        patch_bytes=b"",
        hidden_tests={"tests_hidden/test_x.py": b"def test_ok(): pass\n"},
    )
    outcome, rejected, total = run_s6_wrong_solutions(
        llm, _QualitySandboxRunner(), ctx, requirements_md="# Spec", target_modules=["app/config.py"]
    )
    assert outcome.passed is True
    assert rejected == 3
    assert total == 3


def test_h7_traceability_flags_extra_behavior() -> None:
    """H7 flags tests not mapped to any spec AC as extra_behavior_flags."""
    spec = TaskSpec(
        title="Spec",
        background="bg",
        user_story="story",
        functional_requirements=["req"],
        acceptance_criteria=[AcceptanceCriterion(id="AC-1", given="g", when="w", then="t")],
        pinned_interfaces=[PinnedInterface(kind="route", identifier="GET /x", signature_or_contract="-> 200")],
    )
    suite = GeneratedTestSuite(
        test_code="def test_ac1(): pass\ndef test_extra_unlisted(): pass\n",
        traceability=[TraceabilityEntry(criterion_id="AC-1", test_names=["test_ac1"])],
    )
    mat = build_traceability_matrix(spec, suite)
    assert mat["passed"] is False
    assert mat["extra_behavior_flags"] == ["test_extra_unlisted"]


def test_s3_clarity_ambiguous_vs_hard_task(session: Session, tmp_path: Path) -> None:
    """S3 separates ambiguous_spec from hard_task when independent solver fails."""
    bad_edits = SolverFileEdits(reasoning="fail", files=[FileEdit(path="app/config.py", content="# HARD_FAIL\n")]).model_dump_json()
    ambig_diag = ClarityDiagnosis(
        classification="ambiguous_spec",
        reason="Missing status code for invalid token",
        ambiguous_points=["Error code unspecified"],
    ).model_dump_json()

    llm = LLMClient(FakeLLMClient(responses=[bad_edits, ambig_diag]), session, Settings(_env_file=None))
    ctx = TaskContext(task_dir=tmp_path, repo_base_dir=_SHOP_API_DIR, patch_bytes=b"", hidden_tests={"tests_hidden/t.py": b"def test_a(): pass\n"})
    outcome, status = run_s3_spec_clarity(
        llm, _QualitySandboxRunner(), ctx, requirements_md="# Spec", repo_map={"modules": []}, target_modules=[]
    )
    assert status == "ambiguous_spec"
    assert outcome.passed is False


def test_s5_antileak_detects_solution_and_test_leaks() -> None:
    """S5 rejects requirements containing verbatim implementation lines or test assertions."""
    clean_req = "# Feature\nReturn 400 when quantity is negative.\n"
    patch = "+++ b/app/services/cart.py\n+    total_discount_val = round(subtotal * 0.15, 2) + 1.0\n"
    tests = {"tests_hidden/test_x.py": b"assert resp.json()['discount_total'] == 12.34\n"}

    assert run_s5_antileak(clean_req, patch, tests).passed is True
    leaked_req = clean_req + "total_discount_val = round(subtotal * 0.15, 2) + 1.0\n"
    s5_bad = run_s5_antileak(leaked_req, patch, tests)
    assert s5_bad.passed is False
    assert len(s5_bad.details["leaks"]) == 1


def test_s4_solvability_calibration_and_quality_scorer(session: Session, tmp_path: Path) -> None:
    """S4 records pass@k and QualityScorer produces 0-100 score and decision."""
    fail_edits = SolverFileEdits(reasoning="fail", files=[FileEdit(path="app/config.py", content="# HARD_FAIL\n")]).model_dump_json()
    pass_edits = SolverFileEdits(reasoning="ok", files=[FileEdit(path="app/config.py", content="# OK\n")]).model_dump_json()

    llm = LLMClient(FakeLLMClient(responses=[fail_edits, pass_edits]), session, Settings(_env_file=None))
    ctx = TaskContext(task_dir=tmp_path, repo_base_dir=_SHOP_API_DIR, patch_bytes=b"", hidden_tests={"tests_hidden/t.py": b"def test_a(): pass\n"})
    outcome, pass_k = run_s4_solvability_calibration(
        llm, _QualitySandboxRunner(), ctx, requirements_md="# Spec", repo_map={"modules": []}, target_modules=[], k=2
    )
    assert outcome.passed is True
    assert pass_k == 1.0
    assert outcome.details["passes"] == 1

    scorer = QualityScorer(Settings(_env_file=None, min_quality_score=60.0))
    good = scorer.score(
        hard_gates_passed=True,
        soft_outcomes=[],
        mutation_score=85.0,
        coverage_pct=95.0,
        wrong_solutions_rejected=3,
        wrong_solutions_total=3,
        clarity_status="clear",
        anti_leak_passed=True,
        pass_at_k=1.0,
    )
    assert good.decision == "validated"
    assert good.quality_score == 100.0

    needs_rev = scorer.score(
        hard_gates_passed=True,
        soft_outcomes=[],
        mutation_score=85.0,
        coverage_pct=95.0,
        wrong_solutions_rejected=3,
        wrong_solutions_total=3,
        clarity_status="ambiguous_spec",
        anti_leak_passed=True,
        pass_at_k=1.0,
    )
    assert needs_rev.decision == "needs_review"


def test_full_pipeline_writes_enriched_validation_report(session: Session, tmp_path: Path) -> None:
    """Full pipeline with run_soft_gates=True populates validation_report.json and GateResult rows."""
    repo = ingest_repository(
        session,
        RepoCreateRequest(source_type="sample", source_uri="shop-api", run_baseline=False),
        runner=_QualitySandboxRunner(),
    )

    def _responder(prompt: str) -> str:
        if "FeatureIdea schema" in prompt:
            return FeatureIdea(
                title="Eligibility Threshold Rule",
                category="business_rule_change",
                target_modules=["app/services/pricing.py"],
                estimated_difficulty=2,
                rationale="Fits pricing.",
                summary="Adds eligibility threshold check.",
            ).model_dump_json()
        if "TaskSpec schema" in prompt:
            return TaskSpec(
                title="Eligibility Threshold Rule",
                background="Check eligibility.",
                user_story="As a shopper, I want threshold checks.",
                functional_requirements=["Add eligibility check"],
                acceptance_criteria=[
                    AcceptanceCriterion(id="AC-1", given="amount>=10", when="checking", then="returns true"),
                    AcceptanceCriterion(id="AC-2", given="amount<10", when="checking", then="returns false"),
                ],
                pinned_interfaces=[PinnedInterface(kind="route", identifier="GET /health", signature_or_contract="-> 200")],
            ).model_dump_json()
        if "WrongSolutionsBatch schema" in prompt:
            return WrongSolutionsBatch(
                implementations=[
                    WrongImplementation(kind="ignore_edge_case", edits=SolverFileEdits(reasoning="1", files=[FileEdit(path="app/services/s1_rule.py", content="# WRONG_IMPL 1\n")])),
                    WrongImplementation(kind="off_by_one", edits=SolverFileEdits(reasoning="2", files=[FileEdit(path="app/services/s1_rule.py", content="# WRONG_IMPL 2\n")])),
                    WrongImplementation(kind="missing_validation", edits=SolverFileEdits(reasoning="3", files=[FileEdit(path="app/services/s1_rule.py", content="# WRONG_IMPL 3\n")])),
                ]
            ).model_dump_json()
        if "SolverFileEdits schema" in prompt:
            return SolverFileEdits(
                reasoning="clean impl",
                files=[
                    FileEdit(
                        path="app/services/s1_rule.py",
                        content="def check_amount(amount: int) -> bool:\n    return amount >= 10 and True\n",
                    )
                ],
            ).model_dump_json()
        if "GeneratedTestSuite schema" in prompt:
            return GeneratedTestSuite(
                test_file_path="tests/test_generated_feature.py",
                test_code="def test_ac1(client):\n    assert client.get('/health').status_code == 200\n\ndef test_ac2(client):\n    assert client.get('/products').status_code == 200\n",
                traceability=[
                    TraceabilityEntry(criterion_id="AC-1", test_names=["test_ac1"]),
                    TraceabilityEntry(criterion_id="AC-2", test_names=["test_ac2"]),
                ],
            ).model_dump_json()
        raise AssertionError(f"Unexpected prompt: {prompt[:80]}")

    settings = Settings(_env_file=None, llm_provider="fake", flakiness_runs=2, calibration_k=2, max_mutants=4, tasks_dir=tmp_path)
    llm = LLMClient(FakeLLMClient(responder=_responder), session, settings)
    orch = PipelineOrchestrator(session=session, llm=llm, sandbox=_QualitySandboxRunner(), settings=settings)

    _, tasks = orch.generate_batch(repo, count=1, seed=42, flakiness_runs=2, tasks_root=tmp_path, run_soft_gates=True)
    task = tasks[0]
    assert task.curation_status == "validated"
    assert task.quality_score == 100.0

    report = json.loads((Path(task.package_dir) / "validation_report.json").read_text(encoding="utf-8"))
    assert report["quality_score"] == 100.0
    assert report["decision"] == "validated"
    assert report["metrics"]["mutation_score"] == 100.0
    assert report["metrics"]["coverage"] == 100.0
    assert report["metrics"]["wrong_solutions_rejected"] == 3
    assert report["traceability_matrix"]["passed"] is True
    assert {g["gate_code"] for g in report["soft_gates"]} == {"S1", "S2", "S3", "S4", "S5", "S6"}

    gate_rows = session.exec(select(GateResult).where(GateResult.task_id == task.id)).all()
    assert len(gate_rows) == 14  # H1..H8 + S1..S6
