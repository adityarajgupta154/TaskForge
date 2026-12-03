"""Phase C automated Harbor batch validator, repeatability runner, and ./evidence writer."""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import time
import tomllib
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Literal

from pydantic import BaseModel, Field
from sqlmodel import Session, select

from app.config import Settings, get_settings
from app.db import build_engine, init_db
from app.llm.base import BaseLLMProvider
from app.llm.client import LLMClient, build_provider
from app.models import Attempt, LLMCall, Repo, Task
from app.pipeline.analyzer import analyze_repository
from app.pipeline.harbor_exporter import extract_fail_to_pass_nodeids
from app.pipeline.orchestrator import PipelineOrchestrator
from app.pipeline.taxonomy import FEATURE_TAXONOMY
from app.pipeline.upstream import prepare_upstream_checkout, verify_upstream_baseline
from app.sandbox.base import BaseSandboxRunner, SandboxConfig, sandbox_image_for_language
from app.validation.gates import TaskContext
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
from app.variation.dedup import build_similarity_matrix
from app.variation.metrics import compute_diversity_score


class TaskEvidenceRow(BaseModel):
    """Per-task evidence row matching Phase C summary table schema."""

    task_id: str
    status: str = "validated"
    nop_reward: str = "not_run"
    oracle_reward: str = "not_run"
    f2p_count: int = 0
    p2p_count: int = 0
    mutation_score: float | None = None
    coverage_pct: float | None = None
    wrong_solutions_rejected: int | None = None
    wrong_solutions_total: int | None = None
    anti_leak_passed: bool | None = None
    network_disabled: bool = False
    flaky: bool | None = None
    flaky_tests: list[str] = Field(default_factory=list)
    solver_model: str = ""
    solver_passed: bool | None = None
    solver_tokens: int = 0
    solver_cost_usd: float = 0.0
    total_cost_usd: float = 0.0
    duration_sec: float = 0.0
    passed: bool = False
    notes: str = ""


def _fmt_reward_series(rewards: list[float | None]) -> str:
    if not rewards:
        return "not_run"
    rendered = ["null" if r is None else f"{r:.1f}" if r in (0.0, 1.0) else f"{r:.4f}" for r in rewards]
    if len(set(rendered)) == 1:
        return f"{rendered[0]} ({len(rendered)}/{len(rendered)})"
    return ", ".join(rendered)


def _discover_harbor_task_dirs(root: Path) -> list[Path]:
    """Return direct child Harbor task directories under `root` (skipping internal _dirs)."""
    if not root.is_dir():
        return []
    return sorted(
        p
        for p in root.iterdir()
        if p.is_dir()
        and not p.name.startswith(("_", "."))
        and (p / "task.toml").is_file()
        and (p / "instruction.md").is_file()
    )


def _copy_raw_logs(src_dir: Path, dst_dir: Path) -> None:
    if not src_dir.is_dir() or src_dir.resolve() == dst_dir.resolve():
        return
    if dst_dir.exists():
        shutil.rmtree(dst_dir, ignore_errors=True)
    shutil.copytree(src_dir, dst_dir)


def _load_task_extra_metadata(task_dir: Path, reports_dir: Path) -> dict[str, Any]:
    report_file = reports_dir / f"{task_dir.name}.json"
    if report_file.is_file():
        try:
            return json.loads(report_file.read_text(encoding="utf-8"))
        except Exception:
            return {}
    return {}


def _validate_single_task_extra_checks(
    *,
    task_dir: Path,
    repo_base_dir: Path,
    repo_map: dict[str, Any],
    sandbox: BaseSandboxRunner,
    llm: LLMClient,
    settings: Settings,
    solver_model: str | None = None,
    task_id: str | None = None,
) -> dict[str, Any]:
    """Run S1 mutation, S2 coverage, S5 anti-leak, S6 wrong solutions, and S3/S4 independent solver."""
    instruction_md = (task_dir / "instruction.md").read_text(encoding="utf-8")
    patch_path = task_dir / "solution" / "solution.patch"
    patch_bytes = patch_path.read_bytes() if patch_path.is_file() else b""
    patch_text = patch_bytes.decode("utf-8", errors="replace")
    toml_data = tomllib.loads((task_dir / "task.toml").read_text(encoding="utf-8"))
    meta = toml_data.get("metadata") or {}
    target_modules = [str(m) for m in (meta.get("target_modules") or [])]

    tests_dir = task_dir / "tests"
    test_files = sorted(p for p in tests_dir.glob("test_*.py") if p.is_file())
    hidden_tests = {f"tests_hidden/{p.name}": p.read_bytes() for p in test_files}
    sbx_cfg = SandboxConfig(
        image=sandbox_image_for_language("python"),
        timeout_sec=settings.sandbox_timeout_sec,
        memory_limit=settings.sandbox_memory_limit,
        cpu_limit=settings.sandbox_cpu_limit,
        network="none",
        random_seed=int(meta.get("seed", 42)),
    )
    ctx = TaskContext(
        task_dir=task_dir,
        repo_base_dir=repo_base_dir,
        patch_bytes=patch_bytes,
        hidden_tests=hidden_tests,
        test_command="pytest",
        flakiness_runs=1,
        sandbox_config=sbx_cfg,
        language="python",
    )
    s5_out = run_s5_antileak(instruction_md, patch_text, hidden_tests)
    s1_out, mut_score = run_s1_mutation(sandbox, ctx, max_mutants=settings.max_mutants, target_pct=settings.mutation_target_pct)
    s2_out, cov_pct = run_s2_coverage(sandbox, ctx, target_pct=settings.coverage_target_pct)
    s6_out, ws_rej, ws_tot = run_s6_wrong_solutions(
        llm, sandbox, ctx, requirements_md=instruction_md, target_modules=target_modules, task_id=task_id
    )
    _, clarity_status = run_s3_spec_clarity(
        llm, sandbox, ctx, requirements_md=instruction_md, repo_map=repo_map, target_modules=target_modules, task_id=task_id
    )
    use_model = solver_model or settings.calibration_model or settings.llm_fast_model
    s4_out, pass_k = run_s4_solvability_calibration(
        llm,
        sandbox,
        ctx,
        requirements_md=instruction_md,
        repo_map=repo_map,
        target_modules=target_modules,
        model=use_model,
        k=1,
        task_id=task_id,
    )
    return {
        "mutation_score": mut_score,
        "coverage": cov_pct,
        "wrong_solutions_rejected": ws_rej,
        "wrong_solutions_total": ws_tot,
        "anti_leak_passed": s5_out.passed,
        "clarity": clarity_status,
        "independent_solver": {
            "model": s4_out.details.get("solver_model", use_model),
            "passed": bool(s4_out.details.get("solver_passed", pass_k > 0)),
            "pass_at_k": pass_k,
            "tokens": int(s4_out.details.get("solver_tokens", 0)),
            "cost_usd": float(s4_out.details.get("solver_cost_usd", 0.0)),
            "difficulty_signal": s4_out.details.get("difficulty_signal", "unknown"),
        },
        "s1_passed": s1_out.passed,
        "s2_passed": s2_out.passed,
        "s6_passed": s6_out.passed,
    }


def write_harbor_evidence_folder(
    evidence_dir: Path,
    *,
    task_rows: list[TaskEvidenceRow],
    failure_cases: list[dict[str, Any]],
    manual_fixes: list[str] | None = None,
    repeatability_report: dict[str, Any] | None = None,
    harbor_cli_syntax: list[str] | None = None,
) -> Path:
    """Write Phase C evidence artifacts (`SUMMARY.md`, `FAILURE_CASES.md`, `MANUAL_FIXES.md`, `EVIDENCE_PACK.md`)."""
    out = Path(evidence_dir).resolve()
    out.mkdir(parents=True, exist_ok=True)
    (out / "raw_logs").mkdir(parents=True, exist_ok=True)

    fixes_list = [f.strip() for f in (manual_fixes or []) if f.strip()]
    manual_lines = [
        "# Documented Manual Fixes",
        "",
        *(["- " + item for item in fixes_list] if fixes_list else ["none"]),
        "",
    ]
    (out / "MANUAL_FIXES.md").write_text("\n".join(manual_lines), encoding="utf-8")

    fail_lines = ["# Failure Cases (Rejected & Repaired Tasks)", ""]
    if not failure_cases:
        fail_lines.append("None recorded.")
    else:
        for fc in failure_cases:
            fail_lines.extend(
                [
                    f"## {fc.get('task_id', 'unknown')} ({fc.get('outcome', 'rejected')})",
                    f"- **Stage / Gate:** `{fc.get('stage', 'unknown')}`",
                    f"- **Reason:** {fc.get('reason', 'n/a')}",
                    "",
                ]
            )
            if fc.get("log_excerpt"):
                fail_lines.extend(["```text", str(fc["log_excerpt"])[:1200], "```", ""])
    (out / "FAILURE_CASES.md").write_text("\n".join(fail_lines), encoding="utf-8")

    table_header = [
        "| task | nop reward | oracle reward | F2P count | P2P count | mutation score | coverage | flaky? | solver result | cost/time |",
        "| --- | --- | --- | ---: | ---: | ---: | ---: | --- | --- | --- |",
    ]
    table_rows: list[str] = []
    for r in task_rows:
        mut_str = f"{r.mutation_score:.1f}%" if r.mutation_score is not None else "n/a"
        cov_str = f"{r.coverage_pct:.1f}%" if r.coverage_pct is not None else "n/a"
        flaky_str = "n/a" if r.flaky is None else ("yes (" + ",".join(r.flaky_tests) + ")" if r.flaky else "no (0%)")
        if r.solver_passed is None:
            solver_str = "not_run"
        else:
            status_word = "pass" if r.solver_passed else "fail"
            solver_str = f"{status_word} ({r.solver_model or 'solver'}, {r.solver_tokens} tok, ${r.solver_cost_usd:.4f})"
        cost_time_str = f"${r.total_cost_usd:.4f} / {r.duration_sec:.1f}s"
        table_rows.append(
            f"| {r.task_id} | {r.nop_reward} | {r.oracle_reward} | {r.f2p_count} | {r.p2p_count} "
            f"| {mut_str} | {cov_str} | {flaky_str} | {solver_str} | {cost_time_str} |"
        )

    summary_lines = [
        "# Harbor Validation Summary",
        "",
        f"Generated: {datetime.now(timezone.utc).isoformat()}",
        "",
        *table_header,
        *table_rows,
        "",
    ]
    (out / "SUMMARY.md").write_text("\n".join(summary_lines), encoding="utf-8")

    summary_payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "cli_syntax": harbor_cli_syntax
        or [
            "harbor run -p <task_dir> -a nop -k <repeats> -o <out_dir> --no-delete -y",
            "harbor run -p <task_dir> -a oracle -k <repeats> -o <out_dir> --no-delete -y",
        ],
        "tasks": [r.model_dump() for r in task_rows],
        "failure_cases": failure_cases,
        "manual_fixes": fixes_list or ["none"],
        "repeatability": repeatability_report,
    }
    (out / "summary.json").write_text(json.dumps(summary_payload, indent=2) + "\n", encoding="utf-8")

    pack_lines = [
        "# TaskForge — Phase C Harbor Validation Evidence Pack",
        "",
        f"Generated: {datetime.now(timezone.utc).isoformat()}",
        f"- **Tasks inspected:** {len(task_rows)}",
        f"- **Passed:** {sum(1 for r in task_rows if r.passed)}/{len(task_rows)}",
        f"- **Raw logs directory:** `{(out / 'raw_logs')}`",
        "",
        "## Summary Table",
        "",
        *table_header,
        *table_rows,
        "",
        "## Repeatability Experiment",
        "",
    ]
    if repeatability_report:
        pack_lines.extend(
            [
                f"- **Same-seed exact match (specs & gates):** `{repeatability_report.get('same_seed_exact_match')}`",
                f"- **Different-seed diversity score:** `{repeatability_report.get('alt_seed_diversity_score')}`",
            ]
        )
    else:
        pack_lines.append("- Not executed in this validation pass (run `python -m taskforge repeatability ...`).")
    pack_lines.extend(
        [
            "",
            "## Failure Cases & Repairs",
            "",
            f"- Recorded entries: {len(failure_cases)} (see `FAILURE_CASES.md`).",
            "",
            "## Manual Fixes",
            "",
            *(["- " + item for item in fixes_list] if fixes_list else ["- `none`"]),
            "",
        ]
    )
    (out / "EVIDENCE_PACK.md").write_text("\n".join(pack_lines), encoding="utf-8")
    return out


def validate_harbor_output_dir(
    tasks_dir: Path,
    *,
    evidence_dir: Path,
    repeats: int = 3,
    require_harbor: bool = True,
    command_runner: Callable[..., subprocess.CompletedProcess[str]] | None = None,
    run_extra_checks: bool = False,
    solver_model: str | None = None,
    sandbox_runner: BaseSandboxRunner | None = None,
    llm_client: LLMClient | None = None,
    repo_base_dir: Path | None = None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Validate every Harbor task package under `tasks_dir` and build complete `./evidence` folder."""
    cfg = settings or get_settings()
    t_root = Path(tasks_dir).resolve()
    e_root = Path(evidence_dir).resolve()
    raw_root = e_root / "raw_logs"
    raw_root.mkdir(parents=True, exist_ok=True)

    harbor_ver = ""
    use_harbor = False
    if command_runner is not None:
        use_harbor = True
        harbor_ver = "0.25.0-custom"
    elif require_harbor:
        harbor_ver = assert_harbor_prerequisites()
        use_harbor = True
    else:
        d_ok, _ = check_docker_running()
        h_ok, harbor_ver, _ = check_harbor_cli()
        use_harbor = d_ok and h_ok

    task_dirs = _discover_harbor_task_dirs(t_root)
    if not task_dirs:
        raise ValueError(f"No Harbor task directories found under {t_root}.")

    reports_dir = t_root / "_reports"
    manifest_costs: dict[str, dict[str, Any]] = {}
    if (t_root / "llm_audit.jsonl").is_file():
        for line in (t_root / "llm_audit.jsonl").read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            tid = str(row.get("task_id") or "")
            if tid:
                entry = manifest_costs.setdefault(tid, {"cost": 0.0})
                entry["cost"] += float(row.get("cost_usd", 0.0))

    repo_map_dict: dict[str, Any] = {}
    if run_extra_checks and repo_base_dir is not None:
        repo_map_dict = analyze_repository(repo_base_dir, repo_name="click", language="python", framework="click-cli").model_dump()

    task_rows: list[TaskEvidenceRow] = []
    failure_cases: list[dict[str, Any]] = []

    rejected_root = t_root / "_rejected"
    if rejected_root.is_dir():
        for rdir in sorted(p for p in rejected_root.iterdir() if p.is_dir()):
            failure_cases.append(
                {
                    "task_id": rdir.name,
                    "outcome": "rejected",
                    "stage": "generation_pipeline",
                    "reason": "Rejected during pipeline gate validation or repair exhaustion.",
                }
            )

    # Include attempt repair history if DB exists
    db_file = t_root / ".taskforge_run.db"
    if db_file.is_file():
        eng = build_engine(f"sqlite:///{db_file.as_posix()}")
        with Session(eng) as s:
            for att in s.exec(select(Attempt).order_by(Attempt.id)).all():
                failure_cases.append(
                    {
                        "task_id": att.task_id,
                        "outcome": "repaired_attempt",
                        "stage": att.failed_stage,
                        "reason": att.error_summary,
                    }
                )
        eng.dispose()

    for tdir in task_dirs:
        t0 = time.monotonic()
        toml_data = tomllib.loads((tdir / "task.toml").read_text(encoding="utf-8"))
        meta = toml_data.get("metadata") or {}
        env_cfg = toml_data.get("environment") or {}
        net_ok = str(env_cfg.get("network_mode") or "") == "no-network"

        f2p_file = tdir / "tests" / "fail_to_pass.json"
        p2p_file = tdir / "tests" / "pass_to_pass.json"
        f2p_list = json.loads(f2p_file.read_text(encoding="utf-8")) if f2p_file.is_file() else []
        p2p_list = json.loads(p2p_file.read_text(encoding="utf-8")) if p2p_file.is_file() else []

        rep_json = _load_task_extra_metadata(tdir, reports_dir)
        metrics = rep_json.get("metrics") or {}

        # Always run deterministic S5 anti-leak against instruction.md + solution.patch + test
        inst_txt = (tdir / "instruction.md").read_text(encoding="utf-8")
        patch_txt = (tdir / "solution" / "solution.patch").read_text(encoding="utf-8") if (tdir / "solution" / "solution.patch").is_file() else ""
        test_map = {f"tests_hidden/{p.name}": p.read_bytes() for p in (tdir / "tests").glob("test_*.py")}
        s5 = run_s5_antileak(inst_txt, patch_txt, test_map)
        anti_leak_ok = s5.passed

        if run_extra_checks and sandbox_runner is not None and llm_client is not None and repo_base_dir is not None:
            extra = _validate_single_task_extra_checks(
                task_dir=tdir,
                repo_base_dir=repo_base_dir,
                repo_map=repo_map_dict,
                sandbox=sandbox_runner,
                llm=llm_client,
                settings=cfg,
                solver_model=solver_model,
                task_id=tdir.name,
            )
            metrics.update(extra)
            anti_leak_ok = bool(extra["anti_leak_passed"])

        harbor_res: HarborValidationResult | None = None
        if use_harbor:
            task_log_dir = raw_root / tdir.name
            harbor_res = validate_harbor_task(
                tdir,
                repeats=repeats,
                logs_root=task_log_dir,
                harbor_version=harbor_ver,
                command_runner=command_runner,
            )
            if not harbor_res.passed:
                failure_cases.append(
                    {
                        "task_id": tdir.name,
                        "outcome": "failed_harbor_validation",
                        "stage": "harbor_run",
                        "reason": harbor_res.nop.failure_reason or harbor_res.oracle.failure_reason or "Harbor check failed",
                        "log_excerpt": harbor_res.failure_logs(),
                    }
                )
        else:
            existing_log = t_root / "_harbor_logs" / tdir.name
            if existing_log.is_dir():
                _copy_raw_logs(existing_log, raw_root / tdir.name)

        solver_info = metrics.get("independent_solver") or {}
        nop_str = _fmt_reward_series(harbor_res.nop.rewards) if harbor_res else "not_run"
        ora_str = _fmt_reward_series(harbor_res.oracle.rewards) if harbor_res else "not_run"
        task_passed = (harbor_res.passed if harbor_res else False) and anti_leak_ok and net_ok

        task_rows.append(
            TaskEvidenceRow(
                task_id=tdir.name,
                status="validated" if task_passed else "failed",
                nop_reward=nop_str,
                oracle_reward=ora_str,
                f2p_count=len(f2p_list),
                p2p_count=len(p2p_list) or int(meta.get("pass_to_pass_count") or 0),
                mutation_score=metrics.get("mutation_score"),
                coverage_pct=metrics.get("coverage"),
                wrong_solutions_rejected=metrics.get("wrong_solutions_rejected"),
                wrong_solutions_total=metrics.get("wrong_solutions_total"),
                anti_leak_passed=anti_leak_ok,
                network_disabled=net_ok,
                flaky=harbor_res.flaky if harbor_res else None,
                flaky_tests=harbor_res.flaky_tests if harbor_res else [],
                solver_model=str(solver_info.get("model") or ""),
                solver_passed=solver_info.get("passed"),
                solver_tokens=int(solver_info.get("tokens") or 0),
                solver_cost_usd=float(solver_info.get("cost_usd") or 0.0),
                total_cost_usd=round(float(manifest_costs.get(tdir.name, {}).get("cost", 0.0)), 4),
                duration_sec=round(harbor_res.duration_sec if harbor_res else (time.monotonic() - t0), 2),
                passed=task_passed,
                notes="" if net_ok else "task.toml environment.network_mode != no-network",
            )
        )

    written = write_harbor_evidence_folder(
        e_root,
        task_rows=task_rows,
        failure_cases=failure_cases,
        manual_fixes=None,
    )
    return {
        "evidence_dir": str(written),
        "harbor_version": harbor_ver,
        "tasks": [r.model_dump() for r in task_rows],
        "all_passed": all(r.passed for r in task_rows),
        "failure_count": len(failure_cases),
    }


def _snapshot_batch_signatures(out_dir: Path, tasks: list[Task]) -> list[dict[str, Any]]:
    snaps: list[dict[str, Any]] = []
    for t in tasks:
        pkg = Path(t.package_dir) if t.package_dir else None
        inst = (pkg / "instruction.md").read_text(encoding="utf-8") if pkg and (pkg / "instruction.md").is_file() else ""
        patch = (pkg / "solution" / "solution.patch").read_text(encoding="utf-8") if pkg and (pkg / "solution" / "solution.patch").is_file() else ""
        rep_file = out_dir / "_reports" / f"{t.id}.json"
        gates = json.loads(rep_file.read_text(encoding="utf-8")).get("gates", {}) if rep_file.is_file() else {}
        snaps.append(
            {
                "task_id": t.id,
                "seed": t.seed,
                "title": t.title,
                "category": t.feature_category,
                "difficulty": t.difficulty,
                "status": t.curation_status,
                "instruction_sha256": hashlib.sha256(inst.encode("utf-8")).hexdigest(),
                "patch_sha256": hashlib.sha256(patch.encode("utf-8")).hexdigest(),
                "gates": gates,
                "package_dir": t.package_dir,
            }
        )
    return snaps


def run_harbor_repeatability_experiment(
    *,
    repo_arg: str = "click",
    commit: str | None = None,
    count: int = 5,
    seed: int = 42,
    alt_seed: int = 99,
    out_dir: Path,
    sandbox_runner: BaseSandboxRunner,
    sandbox_mode: str = "local",
    cache_dir: Path | None = None,
    settings: Settings | None = None,
    provider_factory: Callable[[Settings], BaseLLMProvider] | None = None,
    harbor_validate: Literal["auto", "required", "skip"] = "auto",
    harbor_repeats: int = 3,
    harbor_command_runner: Callable[..., subprocess.CompletedProcess[str]] | None = None,
    run_soft_gates: bool = False,
) -> dict[str, Any]:
    """Run generation twice with `seed` (proving match) and once with `alt_seed` (proving distinctness)."""
    cfg = settings or get_settings()
    root = Path(out_dir).resolve()
    root.mkdir(parents=True, exist_ok=True)

    checkout = prepare_upstream_checkout(repo_arg, commit, cache_root=cache_dir)
    baseline_cache = (cache_dir.parent / "baselines") if cache_dir else None
    baseline = verify_upstream_baseline(checkout, sandbox_mode=sandbox_mode, cache_dir=baseline_cache)
    repo_map = analyze_repository(
        checkout.repo_dir,
        repo_name=checkout.spec.slug,
        language=checkout.spec.language,
        framework=checkout.spec.framework,
    )
    cat_pool = [c.id for c in FEATURE_TAXONOMY]
    upstream_meta = {
        "full_name": checkout.spec.full_name,
        "url": checkout.spec.url,
        "release_tag": checkout.release_tag,
        "license": checkout.spec.license,
        "pass_to_pass_ids": baseline.pass_to_pass_ids,
        "baseline_test_count": baseline.baseline_test_count,
    }

    def _exec_one(label: str, run_seed: int) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        sub_out = root / label
        if sub_out.exists():
            shutil.rmtree(sub_out, ignore_errors=True)
        sub_out.mkdir(parents=True, exist_ok=True)
        eng = init_db(build_engine(f"sqlite:///{(sub_out / '.taskforge_run.db').as_posix()}"))
        with Session(eng) as s:
            repo_row = Repo(
                id=f"repo-{hashlib.sha256(f'{checkout.spec.full_name}:{checkout.base_commit}:{label}'.encode()).hexdigest()[:8]}",
                name=checkout.spec.slug,
                source_type="github",
                source_uri=checkout.spec.url,
                local_path=str(checkout.repo_dir),
                base_commit=checkout.base_commit,
                language=checkout.spec.language,
                framework=checkout.spec.framework,
                test_command=checkout.spec.test_command,
                baseline_status="passed",
                baseline_test_count=baseline.baseline_test_count,
                baseline_output=baseline.test_summary,
                repo_map_json=repo_map.model_dump_json(),
                loc_count=repo_map.total_loc,
            )
            s.add(repo_row)
            s.commit()
            s.refresh(repo_row)

            prov = provider_factory(cfg) if provider_factory else build_provider(cfg)
            llm = LLMClient(prov, s, cfg)
            orch = PipelineOrchestrator(
                session=s,
                llm=llm,
                sandbox=sandbox_runner,
                settings=cfg,
                harbor_command_runner=harbor_command_runner,
            )
            _, tasks = orch.generate_batch(
                repo_row,
                count=count,
                seed=run_seed,
                categories=cat_pool,
                flakiness_runs=min(2, harbor_repeats),
                tasks_root=sub_out,
                planner_mode="coverage",
                deduplicate=True,
                run_soft_gates=run_soft_gates,
                export_format="harbor",
                upstream_meta=upstream_meta,
                harbor_validate=harbor_validate,
                harbor_repeats=harbor_repeats,
            )
            snaps = _snapshot_batch_signatures(sub_out, tasks)

            sim_items = []
            div_rows = []
            for snap, task_obj in zip(snaps, tasks):
                if task_obj.curation_status != "validated":
                    continue
                p_dir = Path(task_obj.package_dir)
                inst_txt = (p_dir / "instruction.md").read_text(encoding="utf-8")
                patch_txt = (p_dir / "solution" / "solution.patch").read_text(encoding="utf-8")
                mod_name = ""
                if (p_dir / "task.toml").is_file():
                    mods = (tomllib.loads((p_dir / "task.toml").read_text(encoding="utf-8")).get("metadata") or {}).get("target_modules") or []
                    mod_name = str(mods[0]) if mods else ""
                sim_items.append((task_obj.id, task_obj.title, inst_txt, patch_txt))
                div_rows.append(
                    {
                        "id": task_obj.id,
                        "feature_category": task_obj.feature_category,
                        "difficulty": task_obj.difficulty,
                        "variation_tags": {"code_area": mod_name},
                    }
                )
            sim_res = build_similarity_matrix(sim_items)
            div = compute_diversity_score(div_rows, similarity_matrix=sim_res["matrix"])
        eng.dispose()
        return snaps, div

    snaps_a, div_a = _exec_one(f"seed_{seed}_run1", seed)
    snaps_b, div_b = _exec_one(f"seed_{seed}_run2", seed)
    snaps_c, div_c = _exec_one(f"seed_{alt_seed}", alt_seed)

    # Compare deterministic specs, categories, difficulties, patches, and gate verdicts (ignoring random uuid hex suffix in task_id)
    sig_a = [
        (s["seed"], s["title"], s["category"], s["difficulty"], s["status"], s["instruction_sha256"], s["patch_sha256"], s["gates"])
        for s in snaps_a
    ]
    sig_b = [
        (s["seed"], s["title"], s["category"], s["difficulty"], s["status"], s["instruction_sha256"], s["patch_sha256"], s["gates"])
        for s in snaps_b
    ]
    same_seed_exact_match = (len(sig_a) > 0) and (sig_a == sig_b)

    titles_a = {s["title"] for s in snaps_a}
    titles_c = {s["title"] for s in snaps_c}
    alt_seed_distinct = len(titles_a) > 0 and len(titles_c) > 0 and (titles_a != titles_c)

    report = {
        "repo": checkout.spec.full_name,
        "base_commit": checkout.base_commit,
        "seed": seed,
        "alt_seed": alt_seed,
        "count": count,
        "same_seed_exact_match": same_seed_exact_match,
        "alt_seed_distinct_tasks": alt_seed_distinct,
        "seed_run1_diversity_score": div_a["diversity_score"],
        "seed_run2_diversity_score": div_b["diversity_score"],
        "alt_seed_diversity_score": div_c["diversity_score"],
        "run1": snaps_a,
        "run2": snaps_b,
        "alt_run": snaps_c,
    }
    (root / "repeatability_report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    md_lines = [
        "# Harbor Repeatability Experiment",
        "",
        f"- **Repo / Commit:** `{checkout.spec.full_name}` @ `{checkout.base_commit}`",
        f"- **Same seed (`seed={seed}`) run1 == run2 specs & gates:** `{same_seed_exact_match}`",
        f"- **Different seed (`alt_seed={alt_seed}`) produced distinct tasks:** `{alt_seed_distinct}`",
        f"- **Run1 diversity:** `{div_a['diversity_score']}` | **Alt seed diversity:** `{div_c['diversity_score']}`",
        "",
    ]
    (root / "REPEATABILITY.md").write_text("\n".join(md_lines), encoding="utf-8")
    return report
