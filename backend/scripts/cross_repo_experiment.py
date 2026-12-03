"""Cross-repo & multi-language pipeline runner across shop-api, taskboard, and inventory-service."""

import argparse
import hashlib
import json
import re
import tempfile
from pathlib import Path
from typing import Any

from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app.config import Settings, get_settings
from app.db import build_engine, init_db
from app.llm import FakeLLMClient, LLMClient, build_provider
from app.models import Repo, Task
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
from app.pipeline.ingestion import ingest_repository
from app.pipeline.orchestrator import PipelineOrchestrator
from app.routers.analytics import compute_per_repo_breakdown
from app.sandbox.base import BaseSandboxRunner, SandboxConfig, SandboxResult
from app.sandbox.docker_runner import DockerSandboxRunner
from app.schemas import RepoCreateRequest
from app.services.exporter import generate_evidence_pack_markdown
from app.validation.quality_gates import ClarityDiagnosis, WrongImplementation, WrongSolutionsBatch


class _CrossRepoOfflineSandbox(BaseSandboxRunner):
    """Deterministic sandbox simulator supporting both pytest (Python) and Jest (TS/JS)."""

    _PY_PASS = (
        b'<?xml version="1.0" encoding="utf-8"?>'
        b'<testsuite name="pytest" tests="3" failures="0" errors="0" time="0.12">'
        b'<testcase classname="t" name="test_ac1" time="0.04"/>'
        b'<testcase classname="t" name="test_ac2" time="0.04"/>'
        b'<testcase classname="t" name="test_ac3" time="0.04"/>'
        b"</testsuite>"
    )
    _PY_FAIL = (
        b'<?xml version="1.0" encoding="utf-8"?>'
        b'<testsuite name="pytest" tests="3" failures="1" errors="0" time="0.12">'
        b'<testcase classname="t" name="test_ac1" time="0.04"><failure message="assert 404 == 200">err</failure></testcase>'
        b'<testcase classname="t" name="test_ac2" time="0.04"/>'
        b'<testcase classname="t" name="test_ac3" time="0.04"/>'
        b"</testsuite>"
    )
    _JEST_PASS = json.dumps(
        {
            "success": True,
            "numTotalTests": 3,
            "numPassedTests": 3,
            "numFailedTests": 0,
            "testResults": [
                {
                    "name": "tests/generated_feature.test.ts",
                    "status": "passed",
                    "startTime": 1000,
                    "endTime": 1150,
                    "assertionResults": [
                        {"fullName": "suite ac1", "title": "ac1", "status": "passed", "duration": 40, "failureMessages": []},
                        {"fullName": "suite ac2", "title": "ac2", "status": "passed", "duration": 50, "failureMessages": []},
                        {"fullName": "suite ac3", "title": "ac3", "status": "passed", "duration": 60, "failureMessages": []},
                    ],
                }
            ],
        }
    ).encode("utf-8")
    _JEST_FAIL = json.dumps(
        {
            "success": False,
            "numTotalTests": 3,
            "numPassedTests": 2,
            "numFailedTests": 1,
            "testResults": [
                {
                    "name": "tests_hidden/generated_feature.test.ts",
                    "status": "failed",
                    "startTime": 1000,
                    "endTime": 1150,
                    "assertionResults": [
                        {
                            "fullName": "suite ac1",
                            "title": "ac1",
                            "status": "failed",
                            "duration": 50,
                            "failureMessages": ["Expected status 200, received 404"],
                        },
                        {"fullName": "suite ac2", "title": "ac2", "status": "passed", "duration": 40, "failureMessages": []},
                        {"fullName": "suite ac3", "title": "ac3", "status": "passed", "duration": 40, "failureMessages": []},
                    ],
                }
            ],
        }
    ).encode("utf-8")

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
        is_jest = "jest" in command or "node -e" in command

        if "git apply --check" in command:
            return SandboxResult(command=command, stdout="ok", stderr="", exit_code=0, duration_sec=0.01)
        if "os.getuid()" in command or "process.getuid()" in command:
            return SandboxResult(
                command=command,
                stdout=f"uid=10001 tz=UTC seed={cfg.random_seed}\n",
                stderr="",
                exit_code=0,
                duration_sec=0.01,
            )

        # Fail deliberately wrong S6 implementations and AST/JS mutants
        is_bad_impl = (
            "WRONG_IMPL_MARKER" in patch_text
            or " !== " in patch_text
            or " === " in patch_text and "Math.trunc" not in patch_text and "q === 0" not in patch_text
            or "qty - 10" in patch_text
            or "return value > 1" in patch_text
            or "return value <= 1" in patch_text
        )
        if is_bad_impl and ("tests_hidden" in command):
            return SandboxResult(
                command=command,
                stdout="FAILED mutant / flawed solution caught by hidden tests",
                stderr="",
                exit_code=1,
                duration_sec=0.02,
                collected_files={
                    "/tmp/jest-results.json" if is_jest else "/tmp/junit.xml": self._JEST_FAIL if is_jest else self._PY_FAIL
                },
            )

        # H2 fail-to-pass on unpatched base
        if "tests_hidden" in command and "git apply reference_solution.patch" not in command:
            return SandboxResult(
                command=command,
                stdout="1 failed on base",
                stderr="",
                exit_code=1,
                duration_sec=0.02,
                collected_files={
                    "/tmp/jest-results.json" if is_jest else "/tmp/junit.xml": self._JEST_FAIL if is_jest else self._PY_FAIL
                },
            )

        collected: dict[str, bytes] = {
            "/tmp/jest-results.json" if is_jest else "/tmp/junit.xml": self._JEST_PASS if is_jest else self._PY_PASS
        }
        if collect_paths and "/tmp/coverage.json" in collect_paths:
            cov_files: dict[str, Any] = {}
            for line in patch_text.splitlines():
                if line.startswith("+++ b/"):
                    fp = line[6:].strip()
                    cov_files[fp] = {"summary": {"percent_covered": 95.0}, "executed_lines": list(range(1, 80)), "missing_lines": []}
            collected["/tmp/coverage.json"] = json.dumps({"totals": {"percent_covered": 95.0}, "files": cov_files}).encode("utf-8")

        if collect_paths and "/tmp/jest_cov/coverage-final.json" in collect_paths:
            cov_files = {}
            for line in patch_text.splitlines():
                if line.startswith("+++ b/"):
                    fp = line[6:].strip()
                    cov_files[fp] = {
                        "statementMap": {str(i): {"start": {"line": i}} for i in range(1, 60)},
                        "s": {str(i): 1 for i in range(1, 60)},
                    }
            collected["/tmp/jest_cov/coverage-final.json"] = json.dumps(cov_files).encode("utf-8")

        if collect_paths and "/tmp/jest_cov/coverage-summary.json" in collect_paths:
            collected["/tmp/jest_cov/coverage-summary.json"] = json.dumps(
                {"src/services/inventoryService.ts": {"lines": {"pct": 94.0}}}
            ).encode("utf-8")

        return SandboxResult(command=command, stdout="3 passed", stderr="", exit_code=0, duration_sec=0.03, collected_files=collected)


def _make_cross_repo_responder():
    """Deterministic multi-language LLM responder for offline cross-repo verification."""

    def _respond(prompt: str) -> str:
        is_ts = '"language": "typescript"' in prompt or "src/services/" in prompt or "src/routes/" in prompt
        cat_m = re.search(r"Target category:\s*([a-z_]+)", prompt)
        mod_m = re.search(r"Target module focus:\s*([^\n]+)", prompt)
        diff_m = re.search(r"Target difficulty \(1-5\):\s*(\d+)", prompt) or re.search(r'"estimated_difficulty":\s*(\d+)', prompt)
        seed_m = re.search(r"Seed:\s*(\d+)", prompt)

        cat = cat_m.group(1) if cat_m else "new_feature"
        default_mod = "src/services/inventoryService.ts" if is_ts else "app/services/task_service.py"
        mod = mod_m.group(1).strip() if mod_m else default_mod
        diff = int(diff_m.group(1)) if diff_m else 3
        seed = int(seed_m.group(1)) if seed_m else 42

        if "FeatureIdea schema" in prompt:
            return FeatureIdea(
                title=f"{cat.replace('_', ' ').title()} in {Path(mod).stem} (seed {seed})",
                category=cat,
                target_modules=[mod],
                estimated_difficulty=diff,
                rationale=f"Extends {mod} with {cat} rules.",
                summary=f"Implements {cat} behavior cleanly inside {mod}.",
            ).model_dump_json()

        if "TaskSpec schema" in prompt:
            title_m = re.search(r'"title":\s*"([^"]+)"', prompt)
            title = title_m.group(1) if title_m else "Feature Task"
            return TaskSpec(
                title=title,
                background=f"Targeted {cat} enhancement in {mod}.",
                user_story=f"As an API caller, I need {title.lower()} so responses stay reliable.",
                functional_requirements=[f"Add deterministic {cat} handler in {mod}."],
                acceptance_criteria=[
                    AcceptanceCriterion(id="AC-1", given="valid payload", when="calling service", then="returns 200"),
                    AcceptanceCriterion(id="AC-2", given="invalid payload", when="calling service", then="returns 400"),
                ],
                edge_cases=[f"Edge case {i}" for i in range(max(1, diff))],
                pinned_interfaces=[
                    PinnedInterface(kind="route", identifier=f"GET /v{seed}/check", signature_or_contract="-> {ok}")
                ],
                out_of_scope=["UI changes"],
                new_abstraction_needed=diff >= 4,
            ).model_dump_json()

        if "WrongSolutionsBatch schema" in prompt:
            ext = "ts" if (".ts" in prompt or "inventory" in prompt) else "py"
            base_path = f"src/services/ext_{seed}_wrong.{ext}" if ext == "ts" else f"app/services/ext_{seed}_wrong.py"
            body = (
                "export function checkFeature(): boolean { return false; } // WRONG_IMPL_MARKER\n"
                if ext == "ts"
                else "def check_feature() -> bool:\n    return False  # WRONG_IMPL_MARKER\n"
            )
            return WrongSolutionsBatch(
                implementations=[
                    WrongImplementation(
                        kind=k,
                        edits=SolverFileEdits(reasoning=k, files=[FileEdit(path=base_path, content=body)]),
                    )
                    for k in ("ignore_edge_case", "off_by_one", "missing_validation")
                ]
            ).model_dump_json()

        if "SolverFileEdits schema" in prompt:
            req_title_m = re.search(r"^#\s+(.+)$", prompt, re.MULTILINE)
            title_txt = req_title_m.group(1) if req_title_m else "task"
            tag = hashlib.sha1(title_txt.encode()).hexdigest()[:6]
            is_ts_spec = ".ts" in prompt or "inventory" in prompt or "typescript" in prompt.lower()
            if is_ts_spec:
                path = f"src/services/ext_{tag}.ts"
                content = (
                    f"// Extension {tag}\n"
                    f"export function isValidThreshold_{tag}(value: number): boolean {{\n"
                    f"  return value >= 1 && value === Math.trunc(value);\n"
                    f"}}\n"
                    f"export function evaluate_{tag}(qty: number): number {{\n"
                    f"  return qty + 10;\n"
                    f"}}\n"
                )
            else:
                path = f"app/services/ext_{tag}.py"
                content = (
                    f'"""Extension {tag}."""\n\n'
                    f"def is_valid_threshold_{tag}(value: int) -> bool:\n"
                    f"    return value >= 1\n\n"
                    f"def evaluate_{tag}(qty: int) -> int:\n"
                    f"    return qty + 10\n"
                )
            return SolverFileEdits(
                reasoning=f"Implement {tag}",
                files=[FileEdit(path=path, content=content)],
            ).model_dump_json()

        if "GeneratedTestSuite schema" in prompt:
            is_ts_test = ".test.ts" in prompt
            if is_ts_test:
                return GeneratedTestSuite(
                    test_file_path="tests/generated_feature.test.ts",
                    test_code=(
                        'import request from "supertest";\n'
                        'import { app } from "../src/app";\n'
                        'test("handles valid check", async () => {\n'
                        '  const res = await request(app).get("/health");\n'
                        '  expect(res.status).toBe(200);\n'
                        "});\n"
                        'test("handles invalid input", async () => {\n'
                        '  const res = await request(app).get("/items/MISSING");\n'
                        '  expect(res.status).toBe(404);\n'
                        "});\n"
                    ),
                    traceability=[
                        TraceabilityEntry(criterion_id="AC-1", test_names=["handles valid check"]),
                        TraceabilityEntry(criterion_id="AC-2", test_names=["handles invalid input"]),
                    ],
                ).model_dump_json()
            return GeneratedTestSuite(
                test_file_path="tests/test_generated_feature.py",
                test_code=(
                    "def test_ac1(client):\n    assert client.get('/health').status_code == 200\n\n"
                    "def test_ac2(client):\n    assert client.get('/missing-route').status_code == 404\n"
                ),
                traceability=[
                    TraceabilityEntry(criterion_id="AC-1", test_names=["test_ac1"]),
                    TraceabilityEntry(criterion_id="AC-2", test_names=["test_ac2"]),
                ],
            ).model_dump_json()

        if "ClarityDiagnosis" in prompt:
            return ClarityDiagnosis(classification="hard_task", reason="Clear spec").model_dump_json()

        raise RuntimeError(f"Unexpected prompt: {prompt[:80]}")

    return _respond


def run_cross_repo_experiment(
    *,
    repos: tuple[str, ...] = ("shop-api", "taskboard", "inventory-service"),
    count_per_repo: int = 3,
    seed: int = 100,
    provider_name: str = "fake",
    persist: bool = False,
    flakiness_runs: int = 5,
    max_mutants: int = 6,
    calibration_k: int = 2,
) -> dict[str, Any]:
    """Ingest and generate validated task batches across multiple repos & languages."""
    if persist:
        engine = init_db(build_engine())
        tasks_root = get_settings().tasks_dir
        return _execute(
            engine,
            tasks_root=tasks_root,
            repos=repos,
            count_per_repo=count_per_repo,
            seed=seed,
            provider_name=provider_name,
            flakiness_runs=flakiness_runs,
            max_mutants=max_mutants,
            calibration_k=calibration_k,
        )

    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    SQLModel.metadata.create_all(engine)
    with tempfile.TemporaryDirectory(prefix="taskforge_xrepo_") as tmp:
        return _execute(
            engine,
            tasks_root=Path(tmp),
            repos=repos,
            count_per_repo=count_per_repo,
            seed=seed,
            provider_name=provider_name,
            flakiness_runs=flakiness_runs,
            max_mutants=max_mutants,
            calibration_k=calibration_k,
        )


def _execute(
    engine,
    *,
    tasks_root: Path,
    repos: tuple[str, ...],
    count_per_repo: int,
    seed: int,
    provider_name: str,
    flakiness_runs: int,
    max_mutants: int,
    calibration_k: int,
) -> dict[str, Any]:
    with Session(engine) as session:
        settings = get_settings().model_copy(
            update={
                "llm_provider": provider_name,
                "flakiness_runs": flakiness_runs,
                "max_mutants": max_mutants,
                "tasks_dir": tasks_root,
                "calibration_k": calibration_k,
            }
        )
        if provider_name == "fake":
            provider = FakeLLMClient(responder=_make_cross_repo_responder(), default_cost_usd=0.01)
            sandbox: BaseSandboxRunner = _CrossRepoOfflineSandbox()
        else:
            provider = build_provider(settings)
            sandbox = DockerSandboxRunner()

        llm = LLMClient(provider, session, settings)
        orch = PipelineOrchestrator(session=session, llm=llm, sandbox=sandbox, settings=settings)

        for offset, repo_name in enumerate(repos):
            existing = session.exec(select(Repo).where(Repo.name == repo_name)).first()
            repo = existing or ingest_repository(
                session,
                RepoCreateRequest(source_type="sample", source_uri=repo_name, run_baseline=True),
                settings=settings,
                runner=sandbox,
            )
            orch.generate_batch(
                repo,
                count=count_per_repo,
                seed=seed + offset * 50,
                flakiness_runs=flakiness_runs,
                tasks_root=tasks_root,
                planner_mode="coverage",
                deduplicate=True,
                run_soft_gates=True,
            )

        breakdown = compute_per_repo_breakdown(session)
        evidence_md = generate_evidence_pack_markdown(session)
        return {
            "provider": provider_name,
            "per_repo": breakdown,
            "evidence_pack_sections": len(re.findall(r"^## \d+\.", evidence_md, flags=re.MULTILINE)),
        }


def main() -> None:
    parser = argparse.ArgumentParser(description="Run cross-repo generality experiment across 3 sample repos.")
    parser.add_argument("--count", type=int, default=3)
    parser.add_argument("--seed", type=int, default=100)
    parser.add_argument("--provider", default="fake", choices=["fake", "openai", "gemini"])
    parser.add_argument("--persist", action="store_true", help="Write results into configured SQLite DB and tasks dir.")
    args = parser.parse_args()
    report = run_cross_repo_experiment(
        count_per_repo=args.count,
        seed=args.seed,
        provider_name=args.provider,
        persist=args.persist,
    )
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
