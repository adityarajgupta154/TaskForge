"""Pipeline orchestrator state machine with timeouts and 2-retry repair loop."""

import json
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeoutError
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Literal, Optional
from sqlmodel import Session, select

from app.config import Settings, get_settings
from app.llm.base import LLMAuthError
from app.llm.client import LLMClient
from app.llm.prompts import render_template
from app.logging_config import get_logger
from app.models import Attempt, GateResult, Repo, Run, Task
from app.pipeline.agent_schemas import IdeationInput, SpecWriterInput
from app.pipeline.agents import (
    IdeationAgent,
    ReferenceSolverAgent,
    SpecWriterAgent,
    TestWriterAgent,
    _load_relevant_files,
    build_traceability_matrix,
    check_spec_test_traceability,
    render_requirements_md,
)
from app.pipeline.harbor_exporter import write_harbor_task_package
from app.pipeline.packager import write_task_package
from app.pipeline.taxonomy import (
    FEATURE_TAXONOMY,
    compute_difficulty,
)
from app.sandbox.base import BaseSandboxRunner, SandboxConfig, sandbox_image_for_language
from app.sandbox.docker_runner import DockerSandboxRunner
from app.validation.gates import GateOutcome, TaskContext, is_js_ts_language
from app.validation.harbor_runner import (
    HarborValidationResult,
    assert_harbor_prerequisites,
    check_docker_running,
    check_harbor_cli,
    validate_harbor_task,
)
from app.validation.quality_gates import (
    run_s1_mutation,
    run_s2_coverage,
    run_s3_spec_clarity,
    run_s4_solvability_calibration,
    run_s5_antileak,
    run_s6_wrong_solutions,
)
from app.validation.scorer import QualityScorer
from app.validation.validator import Validator, _load_hidden_tests
from app.variation.dedup import BaseEmbeddingProvider, check_duplicate
from app.variation.novelty import build_upstream_knowledge, check_idea_novelty
from app.variation.planner import CoveragePlanner, plan_from_seed

logger = get_logger(__name__)


def _run_with_timeout(fn: Callable, timeout_sec: int, *args, **kwargs):
    """Execute a pipeline stage under a strict timeout."""
    with ThreadPoolExecutor(max_workers=1) as pool:
        fut = pool.submit(fn, *args, **kwargs)
        try:
            return fut.result(timeout=timeout_sec)
        except FutureTimeoutError as exc:
            raise TimeoutError(f"Pipeline stage exceeded timeout of {timeout_sec}s.") from exc


def _pick_repair_target(failed_gate: str) -> str:
    if failed_gate in ("H2", "H7", "HARBOR_NOP", "HARBOR_DETERMINISM"):
        return "tests"
    if failed_gate in ("H3", "H4", "H8", "HARBOR_ORACLE", "HARBOR_LINT"):
        return "solver"
    return "solver"


class PipelineOrchestrator:
    """Drives batch task generation from Repo Map to validated task packages."""

    def __init__(
        self,
        *,
        session: Session,
        llm: LLMClient,
        sandbox: BaseSandboxRunner | None = None,
        settings: Settings | None = None,
        stage_timeout_sec: int = 120,
        max_repair_retries: int = 2,
        embedder: BaseEmbeddingProvider | None = None,
        harbor_command_runner: Callable | None = None,
    ) -> None:
        self.session = session
        self.llm = llm
        self.sandbox = sandbox or DockerSandboxRunner()
        self.settings = settings or get_settings()
        self.stage_timeout_sec = stage_timeout_sec
        self.max_repair_retries = max_repair_retries
        self.embedder = embedder
        self.harbor_command_runner = harbor_command_runner

        self.ideation = IdeationAgent(llm)
        self.spec_writer = SpecWriterAgent(llm)
        self.solver = ReferenceSolverAgent(llm, self.sandbox)
        self.test_writer = TestWriterAgent(llm)
        self.validator = Validator(runner=self.sandbox)
        self.scorer = QualityScorer(self.settings)

    def _record_gate_results(self, task_id: str, outcomes: list[GateOutcome]) -> None:
        for outcome in outcomes:
            score_val = None
            for key in ("mutation_score", "coverage_pct", "pass_at_k"):
                if key in outcome.details and isinstance(outcome.details[key], (int, float)):
                    score_val = float(outcome.details[key])
                    break
            self.session.add(
                GateResult(
                    task_id=task_id,
                    gate_code=outcome.gate_code,
                    gate_type=outcome.gate_type,
                    passed=outcome.passed,
                    score=score_val,
                    details_json=json.dumps(outcome.details),
                    log_excerpt=outcome.logs[:2000],
                )
            )
        self.session.commit()

    def generate_batch(
        self,
        repo: Repo,
        *,
        count: int = 3,
        seed: int = 42,
        categories: list[str] | None = None,
        flakiness_runs: int | None = None,
        tasks_root: Path | None = None,
        planner_mode: Literal["coverage", "seeded"] = "coverage",
        deduplicate: bool = True,
        run_soft_gates: bool = True,
        export_format: Literal["auto", "harbor", "legacy"] = "auto",
        upstream_meta: dict[str, Any] | None = None,
        resume: bool = False,
        harbor_validate: Literal["auto", "required", "skip"] = "auto",
        harbor_repeats: int = 3,
    ) -> tuple[Run, list[Task]]:
        """Generate `count` tasks for `repo` using coverage/seeded planning, novelty guard, dedup, and repair."""
        run_id = f"run-{uuid.uuid4().hex[:8]}"
        out_root = tasks_root or self.settings.tasks_dir
        out_root.mkdir(parents=True, exist_ok=True)
        flaky_n = flakiness_runs if flakiness_runs is not None else self.settings.flakiness_runs
        cat_pool = categories or [c.id for c in FEATURE_TAXONOMY]
        resolved_format: Literal["harbor", "legacy"] = (
            ("legacy" if repo.source_type == "sample" else "harbor")
            if export_format == "auto"
            else export_format
        )
        u_meta = upstream_meta or {}
        use_harbor_cli = False
        harbor_version = ""
        if resolved_format == "harbor" and harbor_validate != "skip":
            if self.harbor_command_runner is not None:
                use_harbor_cli = True
                harbor_version = "0.25.0-custom"
            elif harbor_validate == "required":
                harbor_version = assert_harbor_prerequisites()
                use_harbor_cli = True
            else:
                d_ok, _ = check_docker_running()
                h_ok, harbor_version, _ = check_harbor_cli()
                use_harbor_cli = d_ok and h_ok

        run = Run(
            id=run_id,
            repo_id=repo.id,
            seed=seed,
            target_count=count,
            categories_json=json.dumps(cat_pool),
            status="running",
            budget_cap_usd=self.settings.run_budget_cap_usd,
            started_at=datetime.now(timezone.utc),
        )
        self.session.add(run)
        self.session.commit()

        repo_map = json.loads(repo.repo_map_json or "{}")
        repo_dir = Path(repo.local_path)
        upstream_knowledge = build_upstream_knowledge(repo_dir, repo_map)
        existing_titles: list[str] = []
        existing_artifacts: list[tuple[str, str, str]] = []
        planner = CoveragePlanner(repo_map, allowed_categories=cat_pool)

        if planner_mode == "coverage" and not resume:
            prior_tasks = self.session.exec(
                select(Task).where(Task.repo_id == repo.id, Task.curation_status == "validated")
            ).all()
            for prior in prior_tasks:
                planner.record_task(
                    category=prior.feature_category,
                    module=prior.package_dir,
                    difficulty=prior.difficulty,
                )
                if prior.title:
                    existing_titles.append(prior.title)
                p_dir = Path(prior.package_dir) if prior.package_dir else None
                if p_dir and (p_dir / "instruction.md").is_file() and (p_dir / "solution" / "solution.patch").is_file():
                    existing_artifacts.append(
                        (
                            prior.id,
                            (p_dir / "instruction.md").read_text(encoding="utf-8"),
                            (p_dir / "solution" / "solution.patch").read_text(encoding="utf-8"),
                        )
                    )
                elif p_dir and (p_dir / "requirements.md").is_file() and (p_dir / "reference_solution.patch").is_file():
                    existing_artifacts.append(
                        (
                            prior.id,
                            (p_dir / "requirements.md").read_text(encoding="utf-8"),
                            (p_dir / "reference_solution.patch").read_text(encoding="utf-8"),
                        )
                    )

        created_tasks: list[Task] = []
        validated_count = 0
        max_attempts = count + (4 if resolved_format == "harbor" else 0)
        idx = 0

        while idx < max_attempts and len(created_tasks) < count if resolved_format != "harbor" else (idx < max_attempts and validated_count < count):
            task_seed = seed if (count == 1 and planner_mode == "seeded") else seed + idx
            idx += 1
            if planner_mode == "seeded":
                plan = plan_from_seed(task_seed, repo_map, allowed_categories=cat_pool)
            else:
                plan = planner.pick_next(task_seed)

            if resume and resolved_format == "harbor":
                prefix = f"{repo.name}-s{task_seed}-"
                existing_dir = next(
                    (
                        d
                        for d in sorted(out_root.iterdir())
                        if d.is_dir()
                        and d.name.startswith(prefix)
                        and (d / "instruction.md").is_file()
                        and (d / "task.toml").is_file()
                        and (d / "solution" / "solve.sh").is_file()
                        and (d / "tests" / "test.sh").is_file()
                        and (d / "environment" / "Dockerfile").is_file()
                    ),
                    None,
                )
                if existing_dir is not None:
                    req_txt = (existing_dir / "instruction.md").read_text(encoding="utf-8")
                    patch_txt = (
                        (existing_dir / "solution" / "solution.patch").read_text(encoding="utf-8")
                        if (existing_dir / "solution" / "solution.patch").is_file()
                        else ""
                    )
                    title_line = next((l[2:].strip() for l in req_txt.splitlines() if l.startswith("# ")), existing_dir.name)
                    existing_titles.append(title_line)
                    existing_artifacts.append((existing_dir.name, req_txt, patch_txt))
                    planner.record_task(category=plan.category, module=plan.target_module, difficulty=plan.target_difficulty)
                    resumed_task = self.session.get(Task, existing_dir.name)
                    if resumed_task is None:
                        resumed_task = Task(
                            id=existing_dir.name,
                            run_id=run_id,
                            repo_id=repo.id,
                            base_commit=repo.base_commit,
                            title=title_line,
                            feature_category=plan.category,
                            difficulty=plan.target_difficulty,
                            requirement_style=plan.requirement_style,
                            test_style=plan.test_style,
                            seed=task_seed,
                            generator_model=self.settings.llm_model,
                            pipeline_stage="completed",
                            pipeline_state="completed",
                            curation_status="validated",
                            package_dir=str(existing_dir),
                            languages_json=json.dumps([repo.language]),
                        )
                    else:
                        resumed_task.run_id = run_id
                        resumed_task.package_dir = str(existing_dir)
                    self.session.add(resumed_task)
                    self.session.commit()
                    created_tasks.append(resumed_task)
                    validated_count += 1
                    continue

            task_id = f"{repo.name}-s{task_seed}-{uuid.uuid4().hex[:6]}"

            task = Task(
                id=task_id,
                run_id=run_id,
                repo_id=repo.id,
                base_commit=repo.base_commit,
                feature_category=plan.category,
                difficulty=plan.target_difficulty,
                requirement_style=plan.requirement_style,
                test_style=plan.test_style,
                seed=task_seed,
                generator_model=self.settings.llm_model,
                pipeline_stage="queued",
                pipeline_state="running",
                curation_status="running",
                languages_json=json.dumps([repo.language]),
            )
            self.session.add(task)
            self.session.commit()

            try:
                task = self._run_single_task(
                    task=task,
                    run=run,
                    repo=repo,
                    repo_dir=repo_dir,
                    repo_map=repo_map,
                    target_module=plan.target_module,
                    target_difficulty=plan.target_difficulty,
                    existing_titles=existing_titles,
                    existing_artifacts=existing_artifacts if deduplicate else [],
                    flakiness_runs=flaky_n,
                    out_root=out_root,
                    run_soft_gates=run_soft_gates,
                    export_format=resolved_format,
                    upstream_knowledge=upstream_knowledge,
                    upstream_meta=u_meta,
                    use_harbor_cli=use_harbor_cli,
                    harbor_repeats=harbor_repeats,
                    harbor_version=harbor_version,
                )
                if task.title:
                    existing_titles.append(task.title)
                if task.curation_status == "validated":
                    planner.record_task(
                        category=task.feature_category,
                        module=plan.target_module,
                        difficulty=task.difficulty,
                    )
                    validated_count += 1
                    p_dir = Path(task.package_dir)
                    if (p_dir / "instruction.md").is_file() and (p_dir / "solution" / "solution.patch").is_file():
                        existing_artifacts.append(
                            (
                                task.id,
                                (p_dir / "instruction.md").read_text(encoding="utf-8"),
                                (p_dir / "solution" / "solution.patch").read_text(encoding="utf-8"),
                            )
                        )
                    elif (p_dir / "requirements.md").is_file() and (p_dir / "reference_solution.patch").is_file():
                        existing_artifacts.append(
                            (
                                task.id,
                                (p_dir / "requirements.md").read_text(encoding="utf-8"),
                                (p_dir / "reference_solution.patch").read_text(encoding="utf-8"),
                            )
                        )
            except LLMAuthError as exc:
                logger.error("LLM authentication failed; aborting batch", extra={"run_id": run.id, "task_id": task.id})
                task.pipeline_stage = "failed"
                task.pipeline_state = "failed"
                task.curation_status = "rejected"
                task.rejection_reason = str(exc)[:500]
                run.status = "failed"
                run.finished_at = datetime.now(timezone.utc)
                self.session.add(task)
                self.session.add(run)
                self.session.commit()
                raise
            except Exception as exc:
                logger.error("Task pipeline failed", extra={"task_id": task.id, "error": str(exc)})
                task.pipeline_stage = "failed"
                task.pipeline_state = "failed"
                task.curation_status = "rejected"
                task.rejection_reason = str(exc)[:500]
                self.session.add(task)
                self.session.commit()
            created_tasks.append(task)

        run.status = "completed"
        run.finished_at = datetime.now(timezone.utc)
        self.session.add(run)
        self.session.commit()
        self.session.refresh(run)
        return run, created_tasks

    def _run_single_task(
        self,
        *,
        task: Task,
        run: Run,
        repo: Repo,
        repo_dir: Path,
        repo_map: dict,
        target_module: str,
        target_difficulty: int,
        existing_titles: list[str],
        existing_artifacts: list[tuple[str, str, str]],
        flakiness_runs: int,
        out_root: Path,
        run_soft_gates: bool = True,
        export_format: Literal["harbor", "legacy"] = "legacy",
        upstream_knowledge: dict[str, Any] | None = None,
        upstream_meta: dict[str, Any] | None = None,
        use_harbor_cli: bool = False,
        harbor_repeats: int = 3,
        harbor_version: str = "",
    ) -> Task:
        task_t0 = time.monotonic()
        u_meta = upstream_meta or {}
        u_knowledge = upstream_knowledge or build_upstream_knowledge(repo_dir, repo_map)
        check_gh = bool(u_meta.get("check_github_issues", False))
        # 1. Ideation + Upstream Novelty Guard (up to 3 ideation attempts)
        task.pipeline_stage = "ideating"
        self.session.add(task)
        self.session.commit()
        local_rejected_titles = list(existing_titles)
        idea = None
        novelty_evidence: dict[str, Any] = {}
        for novelty_try in range(3):
            candidate_idea = _run_with_timeout(
                self.ideation.run,
                self.stage_timeout_sec,
                IdeationInput(
                    repo_map=repo_map,
                    seed=task.seed + novelty_try * 1000,
                    target_category=task.feature_category,
                    target_module=target_module,
                    target_difficulty=target_difficulty,
                    requirement_style=task.requirement_style,
                    test_style=task.test_style,
                    existing_titles=local_rejected_titles,
                    existing_symbols=u_knowledge.get("symbols", [])[:80],
                ),
                run_id=run.id,
                task_id=task.id,
            )
            novelty = check_idea_novelty(
                candidate_idea,
                repo_dir,
                repo_map,
                repo_full_name=str(u_meta.get("full_name") or repo.name),
                base_commit=repo.base_commit,
                upstream_knowledge=u_knowledge,
                check_github_issues=check_gh,
            )
            novelty_evidence = novelty.model_dump()
            if novelty.is_novel:
                idea = candidate_idea
                break
            local_rejected_titles.append(f"{candidate_idea.title} (REJECTED: {novelty.rejection_reason})")

        if idea is None:
            raise ValueError(novelty_evidence.get("rejection_reason") or "Ideation failed novelty check after 3 attempts.")

        task.title = idea.title

        # 2. Spec Writer
        task.pipeline_stage = "writing_spec"
        self.session.add(task)
        self.session.commit()
        relevant_files = _load_relevant_files(repo_dir, idea.target_modules)
        spec = _run_with_timeout(
            self.spec_writer.run,
            self.stage_timeout_sec,
            SpecWriterInput(idea=idea, repo_map=repo_map, relevant_files=relevant_files),
            run_id=run.id,
            task_id=task.id,
            seed=task.seed,
        )
        requirements_md = render_requirements_md(spec)

        # 3. Initial Reference Solver + Test Writer
        sbx_cfg = SandboxConfig(
            image=sandbox_image_for_language(repo.language),
            timeout_sec=self.settings.sandbox_timeout_sec,
            memory_limit=self.settings.sandbox_memory_limit,
            cpu_limit=self.settings.sandbox_cpu_limit,
            random_seed=task.seed,
        )
        default_test_file = (
            "tests/generated_feature.test.ts"
            if repo.language.lower().strip() == "typescript"
            else (
                "tests/generated_feature.test.js"
                if is_js_ts_language(repo.language)
                else "tests/test_generated_feature.py"
            )
        )
        task.pipeline_stage = "solving"
        self.session.add(task)
        self.session.commit()
        patch_text, files_touched, lines_changed = _run_with_timeout(
            self.solver.run,
            self.stage_timeout_sec,
            repo_dir=repo_dir,
            repo_map=repo_map,
            spec=spec,
            requirements_md=requirements_md,
            target_modules=idea.target_modules,
            test_command=repo.test_command,
            sandbox_config=sbx_cfg,
            language=repo.language,
            run_id=run.id,
            task_id=task.id,
            seed=task.seed,
        )

        task.pipeline_stage = "writing_tests"
        self.session.add(task)
        self.session.commit()
        test_suite = _run_with_timeout(
            self.test_writer.run,
            self.stage_timeout_sec,
            repo_map=repo_map,
            spec=spec,
            requirements_md=requirements_md,
            target_modules=idea.target_modules,
            test_file_path=default_test_file,
            run_id=run.id,
            task_id=task.id,
            seed=task.seed,
        )

        # 4. Validate + Automatic Repair Loop (max 2 retries)
        last_gates: list[GateOutcome] = []
        task_dir: Path | None = None
        last_harbor_result: HarborValidationResult | None = None
        passed_all = False
        failure_summary = ""

        for attempt in range(self.max_repair_retries + 1):
            attempt_start = time.monotonic()
            task.pipeline_stage = "validating"
            self.session.add(task)
            self.session.commit()

            difficulty = compute_difficulty(
                lines_changed=lines_changed,
                files_touched=files_touched,
                distinct_modules=len(set(idea.target_modules)),
                new_abstraction=spec.new_abstraction_needed,
                edge_cases_count=len(spec.edge_cases),
            )
            task.difficulty = difficulty
            task.estimated_files_touched = max(1, files_touched)

            trace_matrix = build_traceability_matrix(spec, test_suite)
            h7_ok = bool(trace_matrix["passed"])
            h7_reason = str(trace_matrix["reason"])
            h7_outcome = GateOutcome(
                gate_code="H7",
                gate_type="hard",
                passed=h7_ok,
                reason=h7_reason,
                details=trace_matrix,
            )

            if export_format == "harbor":
                test_filename = Path(test_suite.test_file_path).name or "test_generated_feature.py"
                task_dir = write_harbor_task_package(
                    out_root=out_root,
                    task_id=task.id,
                    title=spec.title,
                    description=idea.summary,
                    repo_full_name=str(u_meta.get("full_name") or "pallets/click"),
                    repo_url=str(u_meta.get("url") or repo.source_uri or "https://github.com/pallets/click.git"),
                    base_commit=repo.base_commit,
                    release_tag=str(u_meta.get("release_tag") or ""),
                    license_name=str(u_meta.get("license") or "BSD-3-Clause"),
                    feature_category=idea.category,
                    difficulty=difficulty,
                    target_modules=idea.target_modules,
                    seed=task.seed,
                    generator_model=self.settings.llm_model,
                    instruction_md=requirements_md,
                    patch_text=patch_text,
                    test_file_path=test_filename,
                    test_code=test_suite.test_code,
                    pass_to_pass_ids=list(u_meta.get("pass_to_pass_ids") or []),
                    novelty_evidence=novelty_evidence,
                    baseline_test_count=int(u_meta.get("baseline_test_count") or repo.baseline_test_count or 0),
                )
                ctx = TaskContext(
                    task_dir=task_dir,
                    repo_base_dir=repo_dir,
                    patch_bytes=patch_text.replace("\r\n", "\n").encode("utf-8"),
                    hidden_tests={f"tests_hidden/{test_filename}": test_suite.test_code.replace("\r\n", "\n").encode("utf-8")},
                    test_command=repo.test_command or "pytest",
                    flakiness_runs=flakiness_runs,
                    sandbox_config=sbx_cfg,
                    language=repo.language,
                )
                if not h7_ok:
                    last_gates = [h7_outcome]
                    failed_gate = "H7"
                    failure_summary = h7_reason
                    failure_logs = h7_reason
                else:
                    report = _run_with_timeout(
                        self.validator.validate_context,
                        self.stage_timeout_sec * 3,
                        ctx,
                        task_id=task.id,
                        flakiness_runs=flakiness_runs,
                    )
                    last_gates = [*report.gates, h7_outcome]
                    if report.passed and use_harbor_cli:
                        last_harbor_result = validate_harbor_task(
                            task_dir,
                            repeats=harbor_repeats,
                            logs_root=out_root / "_harbor_logs" / task.id,
                            harbor_version=harbor_version,
                            command_runner=self.harbor_command_runner,
                        )
                        harbor_gates = last_harbor_result.to_gate_outcomes()
                        last_gates.extend(harbor_gates)
                        if last_harbor_result.passed:
                            passed_all = True
                            break
                        failing_harbor = next((g for g in harbor_gates if not g.passed), None)
                        failed_gate = failing_harbor.gate_code if failing_harbor else "HARBOR_ORACLE"
                        failure_summary = failing_harbor.reason if failing_harbor else "Harbor validation failed."
                        failure_logs = last_harbor_result.failure_logs() or failure_summary
                    elif report.passed:
                        passed_all = True
                        break
                    else:
                        failed_gate = report.failed_gate or "H3"
                        failing_obj = next((g for g in report.gates if g.gate_code == failed_gate), None)
                        failure_summary = failing_obj.reason if failing_obj else "Validation gate failed."
                        failure_logs = failing_obj.logs if failing_obj else failure_summary
            else:
                task_dir = write_task_package(
                    tasks_root=out_root,
                    task_id=task.id,
                    repo_id=repo.id,
                    repo_dir=repo_dir,
                    base_commit=repo.base_commit,
                    title=spec.title,
                    feature_category=idea.category,
                    difficulty=difficulty,
                    estimated_files_touched=files_touched,
                    languages=[repo.language],
                    variation_tags={
                        "code_area": idea.target_modules[0],
                        "requirement_style": idea.requirement_style,
                        "test_style": idea.test_style,
                    },
                    seed=task.seed,
                    generator_model=self.settings.llm_model,
                    requirements_md=requirements_md,
                    patch_text=patch_text,
                    test_file_path=test_suite.test_file_path,
                    test_code=test_suite.test_code,
                    traceability=[t.model_dump() for t in test_suite.traceability],
                    status="running",
                )

                if not h7_ok:
                    last_gates = [h7_outcome]
                    failed_gate = "H7"
                    failure_summary = h7_reason
                    failure_logs = h7_reason
                else:
                    report = _run_with_timeout(
                        self.validator.validate_task_dir,
                        self.stage_timeout_sec * 2,
                        task_dir,
                        flakiness_runs=flakiness_runs,
                        sandbox_config=sbx_cfg,
                    )
                    last_gates = [*report.gates, h7_outcome]
                    if report.passed:
                        passed_all = True
                        break
                    failed_gate = report.failed_gate or "H3"
                    failing_obj = next((g for g in report.gates if g.gate_code == failed_gate), None)
                    failure_summary = failing_obj.reason if failing_obj else "Validation gate failed."
                    failure_logs = failing_obj.logs if failing_obj else failure_summary

            repair_target = _pick_repair_target(failed_gate)
            self.session.add(
                Attempt(
                    task_id=task.id,
                    attempt_number=attempt,
                    failed_stage=failed_gate,
                    repair_target=repair_target,
                    error_summary=failure_summary[:500],
                    duration_sec=round(time.monotonic() - attempt_start, 3),
                )
            )
            self.session.commit()

            if attempt >= self.max_repair_retries:
                break

            task.pipeline_stage = "repairing"
            task.pipeline_state = "repairing"
            self.session.add(task)
            self.session.commit()

            repair_prompt = render_template(
                "repair.txt",
                failed_gate=failed_gate,
                failure_reason=failure_summary,
                error_logs=failure_logs[-3000:],
            )
            if repair_target == "tests":
                test_suite = _run_with_timeout(
                    self.test_writer.run,
                    self.stage_timeout_sec,
                    repo_map=repo_map,
                    spec=spec,
                    requirements_md=requirements_md,
                    target_modules=idea.target_modules,
                    test_file_path=test_suite.test_file_path,
                    repair_feedback=repair_prompt,
                    run_id=run.id,
                    task_id=task.id,
                    seed=task.seed,
                )
            else:
                patch_text, files_touched, lines_changed = _run_with_timeout(
                    self.solver.run,
                    self.stage_timeout_sec,
                    repo_dir=repo_dir,
                    repo_map=repo_map,
                    spec=spec,
                    requirements_md=requirements_md,
                    target_modules=idea.target_modules,
                    test_command=repo.test_command,
                    sandbox_config=sbx_cfg,
                    language=repo.language,
                    repair_feedback=repair_prompt,
                    run_id=run.id,
                    task_id=task.id,
                    seed=task.seed,
                )

        # 5. Soft Gates (S1-S6) & Quality Scorer
        soft_outcomes: list[GateOutcome] = []
        metrics_payload: dict[str, object] = {
            "mutation_score": None,
            "coverage": None,
            "flakiness_rate": 0.0 if passed_all else 1.0,
            "wrong_solutions_rejected": 0,
            "pass_at_k": None,
            "clarity": None,
            "quality_score": 0.0,
            "novelty_evidence": novelty_evidence,
            "harbor_cli_verified": bool(last_harbor_result and last_harbor_result.passed),
            "harbor_validation": (
                {
                    "harbor_version": last_harbor_result.harbor_version,
                    "lint_passed": last_harbor_result.lint_passed,
                    "nop_rewards": last_harbor_result.nop.rewards,
                    "oracle_rewards": last_harbor_result.oracle.rewards,
                    "flaky": last_harbor_result.flaky,
                    "flaky_tests": last_harbor_result.flaky_tests,
                    "raw_logs_dir": last_harbor_result.raw_logs_dir,
                }
                if last_harbor_result is not None
                else None
            ),
            "network_disabled": True,
        }
        final_decision = "validated" if passed_all else "rejected"

        if passed_all and run_soft_gates and task_dir is not None:
            ctx_base = repo_dir if export_format == "harbor" else (task_dir / "repo_base")
            instruction_text = (
                (task_dir / "instruction.md").read_text(encoding="utf-8")
                if export_format == "harbor" and (task_dir / "instruction.md").is_file()
                else requirements_md
            )
            hidden_map = (
                {
                    f"tests_hidden/{Path(test_suite.test_file_path).name}": (
                        task_dir / "tests" / Path(test_suite.test_file_path).name
                    ).read_bytes()
                }
                if export_format == "harbor"
                else _load_hidden_tests(task_dir / "tests")
            )
            ctx = TaskContext(
                task_dir=task_dir,
                repo_base_dir=ctx_base,
                patch_bytes=patch_text.encode("utf-8"),
                hidden_tests=hidden_map,
                test_command=repo.test_command,
                flakiness_runs=flakiness_runs,
                sandbox_config=sbx_cfg,
                language=repo.language,
            )
            s1_out, mut_score = run_s1_mutation(
                self.sandbox, ctx, max_mutants=self.settings.max_mutants, target_pct=self.settings.mutation_target_pct
            )
            s2_out, cov_pct = run_s2_coverage(
                self.sandbox, ctx, target_pct=self.settings.coverage_target_pct
            )
            s5_out = run_s5_antileak(instruction_text, patch_text, ctx.hidden_tests)
            s6_out, ws_rejected, ws_total = run_s6_wrong_solutions(
                self.llm,
                self.sandbox,
                ctx,
                requirements_md=instruction_text,
                target_modules=idea.target_modules,
                run_id=run.id,
                task_id=task.id,
            )
            s3_out, clarity_status = run_s3_spec_clarity(
                self.llm,
                self.sandbox,
                ctx,
                requirements_md=instruction_text,
                repo_map=repo_map,
                target_modules=idea.target_modules,
                run_id=run.id,
                task_id=task.id,
            )
            cal_model = self.settings.calibration_model or self.settings.llm_fast_model
            s4_out, pass_k = run_s4_solvability_calibration(
                self.llm,
                self.sandbox,
                ctx,
                requirements_md=instruction_text,
                repo_map=repo_map,
                target_modules=idea.target_modules,
                model=cal_model,
                k=self.settings.calibration_k,
                run_id=run.id,
                task_id=task.id,
            )
            soft_outcomes = [s1_out, s2_out, s3_out, s4_out, s5_out, s6_out]
            verdict = self.scorer.score(
                hard_gates_passed=True,
                soft_outcomes=soft_outcomes,
                mutation_score=mut_score,
                coverage_pct=cov_pct,
                wrong_solutions_rejected=ws_rejected,
                wrong_solutions_total=ws_total,
                clarity_status=clarity_status,
                anti_leak_passed=s5_out.passed,
                pass_at_k=pass_k,
            )
            metrics_payload.update(
                {
                    "mutation_score": mut_score,
                    "coverage": cov_pct,
                    "wrong_solutions_rejected": ws_rejected,
                    "wrong_solutions_total": ws_total,
                    "pass_at_k": pass_k,
                    "clarity": clarity_status,
                    "quality_score": verdict.quality_score,
                    "quality_breakdown": verdict.breakdown,
                    "independent_solver": {
                        "model": s4_out.details.get("solver_model", cal_model),
                        "passed": bool(s4_out.details.get("solver_passed", pass_k > 0)),
                        "pass_at_k": pass_k,
                        "tokens": int(s4_out.details.get("solver_tokens", 0)),
                        "cost_usd": float(s4_out.details.get("solver_cost_usd", 0.0)),
                        "difficulty_signal": s4_out.details.get("difficulty_signal", "unknown"),
                    },
                }
            )
            final_decision = verdict.decision
            if verdict.decision != "validated" and verdict.reasons:
                failure_summary = "; ".join(verdict.reasons)

        self._record_gate_results(task.id, [*last_gates, *soft_outcomes])

        # Duplicate check after validation passes
        sim_max = 0.0
        nearest_id: str | None = None
        if passed_all and existing_artifacts:
            is_dup, sim_max, nearest_id = check_duplicate(
                requirements_md,
                patch_text,
                existing_artifacts,
                threshold=self.settings.similarity_threshold,
                embedder=self.embedder,
            )
            if is_dup:
                passed_all = False
                final_decision = "rejected"
                failure_summary = (
                    f"Near-duplicate of {nearest_id} "
                    f"(similarity={sim_max:.2f} >= {self.settings.similarity_threshold:.2f})."
                )

        metrics_payload["similarity_score"] = sim_max
        task.similarity_max = sim_max
        task.nearest_task_id = nearest_id
        task.quality_score = float(metrics_payload.get("quality_score") or 0.0)
        task.metrics_json = json.dumps(metrics_payload)
        task.pipeline_stage = "completed" if passed_all else "failed"
        task.pipeline_state = "completed" if passed_all else "failed"
        task.curation_status = final_decision
        task.rejection_reason = "" if final_decision == "validated" else failure_summary[:500]
        task.duration_sec = round(time.monotonic() - task_t0, 2)

        if export_format == "harbor" and task_dir is not None and not passed_all:
            rejected_dir = out_root / "_rejected" / task.id
            rejected_dir.parent.mkdir(parents=True, exist_ok=True)
            if rejected_dir.exists():
                from app.pipeline.packager import _rmtree_force

                _rmtree_force(rejected_dir)
            task_dir.rename(rejected_dir)
            task_dir = rejected_dir

        task.package_dir = str(task_dir) if task_dir else ""
        self.session.add(task)
        self.session.commit()

        if export_format == "harbor" and task_dir is not None and passed_all:
            reports_dir = out_root / "_reports"
            reports_dir.mkdir(parents=True, exist_ok=True)
            (reports_dir / f"{task.id}.json").write_text(
                json.dumps(
                    {
                        "task_id": task.id,
                        "title": task.title,
                        "feature_category": task.feature_category,
                        "difficulty": task.difficulty,
                        "seed": task.seed,
                        "gates": {g.gate_code: g.passed for g in [*last_gates, *soft_outcomes]},
                        "gate_details": [g.model_dump() for g in [*last_gates, *soft_outcomes]],
                        "metrics": metrics_payload,
                        "passed": passed_all,
                    },
                    indent=2,
                )
                + "\n",
                encoding="utf-8",
            )

        if task_dir and (task_dir / "task.json").is_file():
            meta = json.loads((task_dir / "task.json").read_text(encoding="utf-8"))
            meta["gates"] = {g.gate_code: g.passed for g in [*last_gates, *soft_outcomes]}
            meta["metrics"] = metrics_payload
            meta["status"] = task.curation_status
            (task_dir / "task.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")

        report_path = task_dir / "validation_report.json" if task_dir else None
        if report_path is not None and report_path.is_file():
            rep = json.loads(report_path.read_text(encoding="utf-8"))
            existing_codes = {g["gate_code"] for g in rep.get("gates", [])}
            if "H7" not in existing_codes:
                rep["gates"].append(h7_outcome.model_dump())
            rep["soft_gates"] = [g.model_dump() for g in soft_outcomes]
            rep["traceability_matrix"] = h7_outcome.details
            rep["metrics"] = metrics_payload
            rep["quality_score"] = task.quality_score
            rep["decision"] = final_decision
            rep["passed"] = passed_all
            report_path.write_text(json.dumps(rep, indent=2) + "\n", encoding="utf-8")

        return task
