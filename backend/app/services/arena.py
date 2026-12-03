"""Solver Arena runner, hidden-test grader, diff grader, and leaderboard aggregation."""

import json
import time
import uuid
from collections import defaultdict
from pathlib import Path
from typing import Any, Callable, Optional
from sqlmodel import Session, select

from app.config import Settings, get_settings
from app.llm.client import LLMClient, build_provider
from app.llm.prompts import render_template
from app.models import ArenaRun, LLMCall, Repo, Task
from app.pipeline.agent_schemas import SolverFileEdits
from app.pipeline.agents import _format_files_for_prompt, _load_relevant_files, build_patch_from_edits
from app.pipeline.analyzer import analyze_repository, trim_repo_map_to_budget
from app.sandbox.base import BaseSandboxRunner, SandboxConfig, SandboxError, sandbox_image_for_language
from app.sandbox.docker_runner import DockerSandboxRunner
from app.validation.gates import TaskContext, build_test_command, is_js_ts_language
from app.validation.parser import parse_jest_json, parse_junit_xml
from app.validation.validator import _load_hidden_tests


def load_visible_tests(task_dir: Path) -> dict[str, str]:
    """Load ONLY visible tests from task_dir/visible_tests/ (never task_dir/tests/)."""
    vis_dir = task_dir / "visible_tests"
    if not vis_dir.is_dir():
        return {}
    out: dict[str, str] = {}
    for fp in sorted(vis_dir.rglob("*")):
        if fp.is_file() and "__pycache__" not in fp.parts:
            rel = fp.relative_to(vis_dir).as_posix()
            out[rel] = fp.read_text(encoding="utf-8", errors="replace")
    return out


def build_arena_solver_inputs(
    task_dir: Path,
    *,
    repo_map: dict[str, Any],
    target_modules: list[str] | None = None,
) -> dict[str, Any]:
    """Assemble leak-free inputs for an Arena solver (requirements, repo_base files, visible_tests ONLY)."""
    req_path = task_dir / "requirements.md"
    if not req_path.is_file():
        raise ValueError(f"Task '{task_dir.name}' is missing requirements.md.")
    requirements_md = req_path.read_text(encoding="utf-8")
    repo_base = task_dir / "repo_base"
    if not repo_base.is_dir():
        raise ValueError(f"Task '{task_dir.name}' is missing repo_base directory.")

    mods = target_modules or []
    trimmed_map, _, _ = trim_repo_map_to_budget(repo_map, max_tokens=2200, priority_modules=mods)
    relevant_files = _load_relevant_files(repo_base, mods)
    visible_tests = load_visible_tests(task_dir)

    return {
        "requirements_md": requirements_md,
        "repo_base": repo_base,
        "trimmed_map": trimmed_map,
        "relevant_files": relevant_files,
        "visible_tests": visible_tests,
    }


def _resolve_task_runtime(
    session: Session,
    task: Task,
    task_dir: Path,
) -> tuple[Repo | None, str, str, dict[str, Any], list[str]]:
    repo = session.get(Repo, task.repo_id)
    repo_base = task_dir / "repo_base"
    meta_path = task_dir / "task.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.is_file() else {}
    langs = meta.get("languages") or json.loads(task.languages_json or '["python"]')
    language = (repo.language if repo else str(langs[0])).lower().strip()
    test_command = (
        repo.test_command
        if repo
        else ("npx jest" if is_js_ts_language(language) else "pytest")
    )
    if repo and repo.repo_map_json:
        repo_map = json.loads(repo.repo_map_json)
    else:
        fw = repo.framework if repo else ("express" if is_js_ts_language(language) else "fastapi")
        repo_map = analyze_repository(repo_base, repo_name=task.id, language=language, framework=fw).model_dump()

    code_area = str((meta.get("variation_tags") or {}).get("code_area", "")).strip()
    target_modules = [code_area] if code_area else []
    return repo, language, test_command, repo_map, target_modules


def _grade_patch_with_hidden_tests(
    *,
    runner: BaseSandboxRunner,
    task_dir: Path,
    patch_text: str,
    language: str,
    test_command: str,
    sandbox_config: SandboxConfig,
) -> tuple[bool, dict[str, Any]]:
    """Apply candidate patch cleanly in sandbox and grade against hidden tests + regression tests."""
    repo_base = task_dir / "repo_base"
    hidden_tests = _load_hidden_tests(task_dir / "tests")
    if not patch_text.strip():
        return False, {"passed": False, "reason": "Empty patch produced.", "total": 0, "tests_passed": 0, "cases": [], "logs": ""}
    if not hidden_tests:
        return False, {"passed": False, "reason": "Task has no hidden evaluation tests.", "total": 0, "tests_passed": 0, "cases": [], "logs": ""}

    patch_bytes = patch_text.replace("\r\n", "\n").encode("utf-8")
    check_res = runner.run(
        repo_base,
        "git apply --check reference_solution.patch",
        config=sandbox_config,
        extra_files={"reference_solution.patch": patch_bytes},
    )
    if check_res.exit_code != 0:
        return False, {
            "passed": False,
            "reason": "Patch failed to apply cleanly to base commit.",
            "total": 0,
            "tests_passed": 0,
            "cases": [],
            "logs": (check_res.stdout + "\n" + check_res.stderr).strip()[:4000],
        }

    ctx = TaskContext(
        task_dir=task_dir,
        repo_base_dir=repo_base,
        patch_bytes=patch_bytes,
        hidden_tests=hidden_tests,
        test_command=test_command,
        flakiness_runs=1,
        sandbox_config=sandbox_config,
        language=language,
    )
    hidden_cmd, report_path = build_test_command(ctx, "hidden")
    extra = dict(hidden_tests)
    extra["reference_solution.patch"] = patch_bytes
    res = runner.run(
        repo_base,
        f"git apply reference_solution.patch && {hidden_cmd}",
        config=sandbox_config,
        extra_files=extra,
        collect_paths=[report_path],
    )

    suite = None
    if res.collected_files and report_path in res.collected_files:
        try:
            suite = (
                parse_jest_json(res.collected_files[report_path], stdout=res.stdout, stderr=res.stderr)
                if is_js_ts_language(language)
                else parse_junit_xml(res.collected_files[report_path], stdout=res.stdout, stderr=res.stderr)
            )
        except ValueError:
            suite = None

    hidden_ok = (
        res.exit_code == 0
        and suite is not None
        and suite.total > 0
        and suite.failed == 0
        and suite.errors == 0
    )

    # Also verify no regression on existing baseline tests if hidden tests passed
    regression_ok = True
    reg_reason = ""
    if hidden_ok:
        reg_cmd, reg_report = build_test_command(ctx, "existing")
        reg_res = runner.run(
            repo_base,
            f"git apply reference_solution.patch && {reg_cmd}",
            config=sandbox_config,
            extra_files={"reference_solution.patch": patch_bytes},
            collect_paths=[reg_report],
        )
        if reg_res.exit_code != 0:
            regression_ok = False
            reg_reason = "Regressed existing baseline tests."

    overall_ok = hidden_ok and regression_ok
    cases_payload = [c.model_dump() for c in suite.cases] if suite else []
    return overall_ok, {
        "passed": overall_ok,
        "hidden_passed": hidden_ok,
        "regression_passed": regression_ok,
        "reason": (
            f"Passed {suite.passed}/{suite.total} hidden tests without regression."
            if overall_ok and suite
            else (reg_reason or "Hidden evaluation tests failed.")
        ),
        "total": suite.total if suite else 0,
        "tests_passed": suite.passed if suite else 0,
        "failed": suite.failed if suite else 0,
        "errors": suite.errors if suite else 0,
        "cases": cases_payload,
        "logs": f"{res.stdout}\n{res.stderr}".strip()[:4000],
    }


def run_arena_model(
    session: Session,
    *,
    task: Task,
    model: str,
    k_attempts: int = 1,
    settings: Settings | None = None,
    runner: BaseSandboxRunner | None = None,
    llm_factory: Optional[Callable[[Session, Settings], LLMClient]] = None,
) -> ArenaRun:
    """Run an AI model against task repo_base using ONLY requirements + visible tests, then grade."""
    cfg = settings or get_settings()
    sbx = runner or DockerSandboxRunner()
    task_dir = Path(task.package_dir) if task.package_dir else (cfg.tasks_dir / task.id)
    if not task_dir.is_dir():
        raise ValueError(f"Task package directory not found for '{task.id}'.")

    _, language, test_command, repo_map, target_modules = _resolve_task_runtime(session, task, task_dir)
    inputs = build_arena_solver_inputs(task_dir, repo_map=repo_map, target_modules=target_modules)
    sbx_cfg = SandboxConfig(
        image=sandbox_image_for_language(language),
        timeout_sec=cfg.sandbox_timeout_sec,
        memory_limit=cfg.sandbox_memory_limit,
        cpu_limit=cfg.sandbox_cpu_limit,
        random_seed=task.seed,
    )

    llm = (
        llm_factory(session, cfg)
        if llm_factory is not None
        else LLMClient(build_provider(cfg), session, cfg)
    )

    run_id = f"arena-{uuid.uuid4().hex[:8]}"
    t0 = time.monotonic()
    steps: list[dict[str, Any]] = [
        {
            "step": "prepare_workspace",
            "status": "passed",
            "summary": f"Loaded requirements.md + {len(inputs['relevant_files'])} source file(s) + {len(inputs['visible_tests'])} visible test(s) (hidden tests isolated).",
            "duration_sec": 0.01,
        }
    ]

    visible_text = (
        _format_files_for_prompt(inputs["visible_tests"])
        if inputs["visible_tests"]
        else "(none provided — validate against existing repository baseline tests)"
    )

    best_patch = ""
    best_grade: dict[str, Any] = {}
    passes = 0
    attempt_1_passed = False
    error_msg = ""

    for attempt_idx in range(max(1, k_attempts)):
        step_t0 = time.monotonic()
        prompt = render_template(
            "arena_solver.txt",
            requirements_md=inputs["requirements_md"],
            repo_map_json=json.dumps(inputs["trimmed_map"], indent=2),
            relevant_files_text=_format_files_for_prompt(inputs["relevant_files"]),
            visible_tests_text=visible_text,
            repair_block="" if attempt_idx == 0 else f"Attempt {attempt_idx + 1}/{k_attempts}: refine edge cases.",
        )

        # Call solver via LLMClient (hidden tests NEVER appear in prompt)
        edits = llm.complete_json(
            prompt,
            SolverFileEdits,
            model=model,
            temperature=0.2 if attempt_idx == 0 else 0.4,
            task_id=task.id,
            stage=f"arena_solve:{run_id}",
            use_cache=False,
        )
        patch_text, files_touched, lines_changed = build_patch_from_edits(inputs["repo_base"], edits)
        steps.append(
            {
                "step": f"solve_attempt_{attempt_idx + 1}",
                "status": "passed" if patch_text.strip() else "failed",
                "summary": f"Model '{model}' generated diff touching {files_touched} file(s), {lines_changed} line(s).",
                "duration_sec": round(time.monotonic() - step_t0, 3),
            }
        )

        # Solver self-check in sandbox against visible/baseline tests ONLY (NEVER tests_hidden)
        vis_ctx = TaskContext(
            task_dir=task_dir,
            repo_base_dir=inputs["repo_base"],
            patch_bytes=patch_text.encode("utf-8"),
            hidden_tests={},  # Explicitly empty: hidden tests NEVER passed to solver sandbox
            test_command=test_command,
            flakiness_runs=1,
            sandbox_config=sbx_cfg,
            language=language,
        )
        vis_cmd, _ = build_test_command(vis_ctx, "existing")
        vis_extra: dict[str, bytes] = {"reference_solution.patch": patch_text.encode("utf-8")}
        for v_rel, v_content in inputs["visible_tests"].items():
            vis_extra[f"visible_tests/{v_rel}"] = v_content.encode("utf-8")

        vis_t0 = time.monotonic()
        try:
            vis_res = sbx.run(
                inputs["repo_base"],
                f"git apply reference_solution.patch && {vis_cmd}",
                config=sbx_cfg,
                extra_files=vis_extra,
            )
            vis_ok = vis_res.exit_code == 0
        except SandboxError as exc:
            vis_ok = False
            error_msg = str(exc)

        steps.append(
            {
                "step": f"visible_check_{attempt_idx + 1}",
                "status": "passed" if vis_ok else "failed",
                "summary": "Baseline/visible suite passed in sandbox." if vis_ok else (error_msg or "Baseline/visible check failed."),
                "duration_sec": round(time.monotonic() - vis_t0, 3),
            }
        )

        # Grade against hidden tests after solver finishes
        grade_t0 = time.monotonic()
        try:
            attempt_passed, grade_info = _grade_patch_with_hidden_tests(
                runner=sbx,
                task_dir=task_dir,
                patch_text=patch_text,
                language=language,
                test_command=test_command,
                sandbox_config=sbx_cfg,
            )
        except SandboxError as exc:
            attempt_passed = False
            error_msg = str(exc)
            grade_info = {"passed": False, "reason": str(exc), "total": 0, "tests_passed": 0, "cases": [], "logs": str(exc)}

        steps.append(
            {
                "step": f"hidden_grade_{attempt_idx + 1}",
                "status": "passed" if attempt_passed else "failed",
                "summary": str(grade_info.get("reason", "")),
                "duration_sec": round(time.monotonic() - grade_t0, 3),
            }
        )

        if attempt_idx == 0:
            attempt_1_passed = attempt_passed
        if attempt_passed:
            passes += 1
        if attempt_passed or not best_patch:
            best_patch = patch_text
            best_grade = grade_info

    # Sum tokens & cost recorded for this arena run
    calls = session.exec(select(LLMCall).where(LLMCall.stage == f"arena_solve:{run_id}")).all()
    in_tok = sum(c.input_tokens for c in calls)
    out_tok = sum(c.output_tokens for c in calls)
    cost_usd = round(sum(c.cost_usd for c in calls), 6)

    arena_run = ArenaRun(
        id=run_id,
        task_id=task.id,
        repo_id=task.repo_id,
        model=model,
        mode="model",
        k_attempts=max(1, k_attempts),
        passes_count=passes,
        passed=passes > 0,
        pass_at_1=1.0 if attempt_1_passed else 0.0,
        pass_at_k=1.0 if passes > 0 else 0.0,
        duration_sec=round(time.monotonic() - t0, 3),
        input_tokens=in_tok,
        output_tokens=out_tok,
        cost_usd=cost_usd,
        patch_text=best_patch,
        steps_json=json.dumps(steps),
        test_results_json=json.dumps(best_grade),
        error_message=error_msg[:500],
    )
    session.add(arena_run)
    session.commit()
    session.refresh(arena_run)
    return arena_run


def grade_pasted_diff(
    session: Session,
    *,
    task: Task,
    patch_text: str,
    label: str = "manual-diff",
    settings: Settings | None = None,
    runner: BaseSandboxRunner | None = None,
) -> ArenaRun:
    """Grade a user-submitted unified diff inside sandbox against hidden tests (FR-20)."""
    cfg = settings or get_settings()
    sbx = runner or DockerSandboxRunner()
    task_dir = Path(task.package_dir) if task.package_dir else (cfg.tasks_dir / task.id)
    if not task_dir.is_dir():
        raise ValueError(f"Task package directory not found for '{task.id}'.")

    _, language, test_command, _, _ = _resolve_task_runtime(session, task, task_dir)
    sbx_cfg = SandboxConfig(
        image=sandbox_image_for_language(language),
        timeout_sec=cfg.sandbox_timeout_sec,
        memory_limit=cfg.sandbox_memory_limit,
        cpu_limit=cfg.sandbox_cpu_limit,
        random_seed=task.seed,
    )

    t0 = time.monotonic()
    error_msg = ""
    try:
        passed, grade_info = _grade_patch_with_hidden_tests(
            runner=sbx,
            task_dir=task_dir,
            patch_text=patch_text,
            language=language,
            test_command=test_command,
            sandbox_config=sbx_cfg,
        )
    except SandboxError as exc:
        passed = False
        error_msg = str(exc)
        grade_info = {"passed": False, "reason": str(exc), "total": 0, "tests_passed": 0, "cases": [], "logs": str(exc)}

    steps = [
        {
            "step": "pasted_diff_apply_and_grade",
            "status": "passed" if passed else "failed",
            "summary": str(grade_info.get("reason", "")),
            "duration_sec": round(time.monotonic() - t0, 3),
        }
    ]
    arena_run = ArenaRun(
        id=f"arena-{uuid.uuid4().hex[:8]}",
        task_id=task.id,
        repo_id=task.repo_id,
        model=(label or "manual-diff").strip(),
        mode="pasted_diff",
        k_attempts=1,
        passes_count=1 if passed else 0,
        passed=passed,
        pass_at_1=1.0 if passed else 0.0,
        pass_at_k=1.0 if passed else 0.0,
        duration_sec=round(time.monotonic() - t0, 3),
        input_tokens=0,
        output_tokens=0,
        cost_usd=0.0,
        patch_text=patch_text.replace("\r\n", "\n"),
        steps_json=json.dumps(steps),
        test_results_json=json.dumps(grade_info),
        error_message=error_msg[:500],
    )
    session.add(arena_run)
    session.commit()
    session.refresh(arena_run)
    return arena_run


def compute_leaderboard(session: Session, *, include_manual: bool = False) -> dict[str, Any]:
    """Compute pass@1 leaderboard per model, broken down by feature category and difficulty."""
    runs = session.exec(select(ArenaRun).order_by(ArenaRun.created_at.desc())).all()
    if not include_manual:
        runs = [r for r in runs if r.mode == "model"]
    tasks_by_id = {t.id: t for t in session.exec(select(Task)).all()}

    by_model: dict[str, list[ArenaRun]] = defaultdict(list)
    by_cat: dict[tuple[str, str], list[ArenaRun]] = defaultdict(list)
    by_diff: dict[tuple[str, int], list[ArenaRun]] = defaultdict(list)

    for run in runs:
        by_model[run.model].append(run)
        t = tasks_by_id.get(run.task_id)
        if t is not None:
            by_cat[(run.model, t.feature_category)].append(run)
            by_diff[(run.model, t.difficulty)].append(run)

    models_summary: list[dict[str, Any]] = []
    for model_name, m_runs in by_model.items():
        n = len(m_runs)
        p1 = round(100.0 * sum(r.pass_at_1 for r in m_runs) / n, 1)
        pk = round(100.0 * sum(r.pass_at_k for r in m_runs) / n, 1)
        avg_dur = round(sum(r.duration_sec for r in m_runs) / n, 2)
        tot_tokens = sum(r.input_tokens + r.output_tokens for r in m_runs)
        tot_cost = round(sum(r.cost_usd for r in m_runs), 4)
        models_summary.append(
            {
                "model": model_name,
                "runs": n,
                "tasks_evaluated": len({r.task_id for r in m_runs}),
                "passed_count": int(sum(1 for r in m_runs if r.pass_at_1 >= 1.0)),
                "pass_at_1_pct": p1,
                "pass_at_k_pct": pk,
                "avg_duration_sec": avg_dur,
                "total_tokens": tot_tokens,
                "total_cost_usd": tot_cost,
            }
        )
    models_summary.sort(key=lambda r: (-r["pass_at_1_pct"], r["avg_duration_sec"], r["model"]))

    cat_rows = [
        {
            "model": m,
            "category": cat,
            "runs": len(items),
            "passed": int(sum(1 for r in items if r.pass_at_1 >= 1.0)),
            "pass_at_1_pct": round(100.0 * sum(r.pass_at_1 for r in items) / len(items), 1),
        }
        for (m, cat), items in sorted(by_cat.items())
    ]

    diff_rows = [
        {
            "model": m,
            "difficulty": diff,
            "runs": len(items),
            "passed": int(sum(1 for r in items if r.pass_at_1 >= 1.0)),
            "pass_at_1_pct": round(100.0 * sum(r.pass_at_1 for r in items) / len(items), 1),
        }
        for (m, diff), items in sorted(by_diff.items())
    ]

    return {
        "total_runs": len(runs),
        "models": models_summary,
        "by_category": cat_rows,
        "by_difficulty": diff_rows,
    }
