"""Tests proving generality across taskboard (Python) and inventory-service (Node/TS/Jest)."""

import json
from pathlib import Path

from fastapi.testclient import TestClient
from sqlmodel import Session

from app.db import get_session
from app.main import app
from app.pipeline.agent_schemas import (
    AcceptanceCriterion,
    GeneratedTestSuite,
    PinnedInterface,
    TaskSpec,
    TraceabilityEntry,
)
from app.pipeline.agents import build_traceability_matrix
from app.pipeline.analyzer import analyze_repository
from app.pipeline.ingestion import detect_stack, ingest_repository
from app.routers.repos import get_sandbox_runner
from app.sandbox.base import BaseSandboxRunner, SandboxConfig, SandboxResult, sandbox_image_for_language
from app.schemas import RepoCreateRequest
from app.validation.gates import TaskContext
from app.validation.parser import parse_jest_json
from app.validation.quality_gates import generate_jsts_mutants, run_s2_coverage
from app.validation.validator import Validator
from scripts.cross_repo_experiment import _CrossRepoOfflineSandbox, run_cross_repo_experiment

_SAMPLE_ROOT = Path(__file__).resolve().parents[2] / "sample_repos"
_TASKBOARD_DIR = _SAMPLE_ROOT / "taskboard"
_INVENTORY_DIR = _SAMPLE_ROOT / "inventory-service"


def test_detect_and_analyze_taskboard_and_inventory_service(session: Session) -> None:
    """Ingest/analyze Python taskboard and TypeScript inventory-service with TreeSitterJSAnalyzer."""
    assert detect_stack(_TASKBOARD_DIR) == ("python", "fastapi", "pytest")
    assert detect_stack(_INVENTORY_DIR) == ("typescript", "express", "npm test")
    assert sandbox_image_for_language("typescript") == "taskforge-sandbox-node:20"
    assert sandbox_image_for_language("python") == "taskforge-sandbox-py:3.11"

    tb_map = analyze_repository(_TASKBOARD_DIR, repo_name="taskboard", language="python", framework="fastapi")
    assert "docs/KNOWN_ISSUES.md" not in tb_map.file_tree
    assert ("GET", "/tasks/overdue") in {(r.method, r.path) for r in tb_map.routes}
    assert {"Project", "TaskItem", "Member"} <= {m.name for m in tb_map.data_models}

    inv_map = analyze_repository(_INVENTORY_DIR, repo_name="inventory-service", language="typescript", framework="express")
    assert "docs/KNOWN_ISSUES.md" not in inv_map.file_tree
    assert inv_map.total_loc > 250
    inv_routes = {(r.method, r.path) for r in inv_map.routes}
    assert ("GET", "/health") in inv_routes
    assert ("POST", "/transfers") in inv_routes
    assert ("GET", "/warehouses/:warehouseId/valuation") in inv_routes
    assert {"Warehouse", "SkuItem", "Reservation"} <= {m.name for m in inv_map.data_models}
    assert ("src.services.inventoryService", "src.store.memoryStore") in {
        (e.source, e.target) for e in inv_map.dependency_graph
    }

    runner = _CrossRepoOfflineSandbox()
    inv_repo = ingest_repository(
        session,
        RepoCreateRequest(source_type="sample", source_uri="inventory-service", run_baseline=True),
        runner=runner,
    )
    assert inv_repo.language == "typescript"
    assert inv_repo.baseline_status == "passed"
    assert inv_repo.baseline_test_count == 3


def test_parse_jest_json_handles_pass_fail_and_compile_errors() -> None:
    """parse_jest_json distinguishes passing assertions, failures, and TS/module compile errors."""
    ok_payload = json.dumps(
        {
            "testResults": [
                {
                    "name": "/workspace/tests/items.test.ts",
                    "status": "passed",
                    "startTime": 1000,
                    "endTime": 1250,
                    "assertionResults": [
                        {"fullName": "items GET /items", "title": "GET /items", "status": "passed", "duration": 20, "failureMessages": []},
                        {"fullName": "items skipped case", "title": "skipped case", "status": "pending", "duration": 0, "failureMessages": []},
                    ],
                }
            ]
        }
    ).encode("utf-8")
    parsed_ok = parse_jest_json(ok_payload)
    assert parsed_ok.total == 2
    assert parsed_ok.passed == 1
    assert parsed_ok.skipped == 1
    assert parsed_ok.has_import_or_collection_error is False

    err_payload = json.dumps(
        {
            "testResults": [
                {
                    "name": "/workspace/tests_hidden/feature.test.ts",
                    "status": "failed",
                    "message": "Cannot find module '../src/newThing' from 'tests_hidden/feature.test.ts'",
                    "assertionResults": [],
                }
            ]
        }
    ).encode("utf-8")
    parsed_err = parse_jest_json(err_payload)
    assert parsed_err.errors == 1
    assert parsed_err.has_import_or_collection_error is True


def test_jest_validator_traceability_mutants_and_coverage(tmp_path: Path) -> None:
    """Validator H1-H8, H7 traceability, S1 JS mutants, and S2 Jest coverage work end-to-end."""
    spec = TaskSpec(
        title="Reject same warehouse transfer",
        background="bg",
        user_story="story",
        functional_requirements=["reject same warehouse"],
        acceptance_criteria=[AcceptanceCriterion(id="AC-1", given="same warehouse", when="transfer", then="400")],
        pinned_interfaces=[PinnedInterface(kind="route", identifier="POST /transfers", signature_or_contract="-> 400")],
    )
    js_suite = GeneratedTestSuite(
        test_file_path="tests/generated_feature.test.ts",
        test_code='import request from "supertest";\ntest("rejects same warehouse", async () => { expect(400).toBe(400); });\n',
        traceability=[TraceabilityEntry(criterion_id="AC-1", test_names=["rejects same warehouse"])],
    )
    matrix = build_traceability_matrix(spec, js_suite)
    assert matrix["passed"] is True

    task_dir = tmp_path / "inv-task-1"
    (task_dir / "repo_base" / "src" / "services").mkdir(parents=True)
    (task_dir / "repo_base" / "tests").mkdir(parents=True)
    (task_dir / "tests").mkdir(parents=True)
    (task_dir / "repo_base" / "src" / "services" / "rule.ts").write_text(
        "export function validQty(q: number): boolean {\n  return q > 0;\n}\n",
        encoding="utf-8",
    )
    (task_dir / "task.json").write_text(
        json.dumps({"task_id": "inv-task-1", "languages": ["typescript"], "status": "draft"}),
        encoding="utf-8",
    )
    patch_txt = (
        "diff --git a/src/services/rule.ts b/src/services/rule.ts\n"
        "--- a/src/services/rule.ts\n+++ b/src/services/rule.ts\n"
        "@@ -1,3 +1,4 @@\n"
        " export function validQty(q: number): boolean {\n"
        "+  if (q === 0) { return false; }\n"
        "   return q > 0;\n"
        " }\n"
    )
    (task_dir / "reference_solution.patch").write_text(patch_txt, encoding="utf-8")
    (task_dir / "tests" / "generated_feature.test.ts").write_text(js_suite.test_code, encoding="utf-8")

    report = Validator(runner=_CrossRepoOfflineSandbox()).validate_task_dir(task_dir, flakiness_runs=3)
    assert report.passed is True
    assert [g.gate_code for g in report.gates] == ["H1", "H8", "H2", "H3", "H4", "H5", "H6"]

    run_sh = (task_dir / "run.sh").read_text(encoding="utf-8")
    assert "taskforge-sandbox-node:20" in run_sh
    assert "npx jest" in run_sh

    mutants = generate_jsts_mutants(task_dir / "repo_base", patch_txt, max_mutants=4)
    assert mutants and "===" not in mutants[0][1] or "!==" in mutants[0][1]

    ctx = TaskContext(
        task_dir=task_dir,
        repo_base_dir=task_dir / "repo_base",
        patch_bytes=patch_txt.encode("utf-8"),
        hidden_tests={"tests_hidden/generated_feature.test.ts": js_suite.test_code.encode("utf-8")},
        test_command="npm test",
        language="typescript",
        sandbox_config=SandboxConfig(image="taskforge-sandbox-node:20"),
    )
    s2_out, cov_pct = run_s2_coverage(_CrossRepoOfflineSandbox(), ctx, target_pct=90.0)
    assert s2_out.passed is True
    assert cov_pct >= 90.0


def test_cross_repo_experiment_and_per_repo_api(session: Session) -> None:
    """Runs pipeline across shop-api, taskboard, and inventory-service (>=3 validated tasks each) & verifies API."""
    report = run_cross_repo_experiment(
        count_per_repo=3,
        seed=100,
        provider_name="fake",
        persist=False,
        flakiness_runs=2,
        max_mutants=2,
        calibration_k=1,
    )
    assert report["evidence_pack_sections"] == 10
    by_name = {row["repo_name"]: row for row in report["per_repo"]}
    assert set(by_name.keys()) == {"shop-api", "taskboard", "inventory-service"}
    for name, row in by_name.items():
        assert row["tasks_validated"] >= 3, f"{name} had fewer than 3 validated tasks"
        assert row["validation_pass_rate"] > 0
        assert row["diversity_score"] > 0

    # Also verify GET /analytics/per-repo & Section 8 of Evidence Pack via FastAPI with demo load
    app.dependency_overrides[get_session] = lambda: (yield session)
    try:
        with TestClient(app) as client:
            client.post("/demo/load")
            per_repo = client.get("/analytics/per-repo")
            assert per_repo.status_code == 200
            rows = {r["repo_name"]: r for r in per_repo.json()["repos"]}
            assert {"shop-api", "taskboard", "inventory-service"} <= set(rows.keys())
            assert rows["inventory-service"]["tasks_validated"] >= 3
            assert rows["inventory-service"]["mean_mutation_score"] > 0
            assert rows["inventory-service"]["diversity_score"] > 0

            pack = client.get("/exports/evidence-pack")
            assert pack.status_code == 200
            assert "| inventory-service | typescript | express |" in pack.text
            assert "| taskboard | python | fastapi |" in pack.text

            # Verify live SSE re-validation selects Node/Jest for TypeScript tasks
            app.dependency_overrides[get_sandbox_runner] = lambda: _CrossRepoOfflineSandbox()
            sse_lines: list[str] = []
            with client.stream("GET", "/tasks/demo-inv-17/revalidate/stream") as stream:
                assert stream.status_code == 200
                for line in stream.iter_lines():
                    if line:
                        sse_lines.append(line)
            assert any("npx jest" in line for line in sse_lines)
    finally:
        app.dependency_overrides.clear()
