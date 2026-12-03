"""Unified CLI entrypoint: python -m taskforge generate --repo click --commit <sha> --count 5 --seed 42 --out ./output."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
from pathlib import Path
from typing import Any

# Ensure `backend/` is importable regardless of current working directory
_BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(_BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(_BACKEND_ROOT))

from sqlmodel import Session, select

from app.config import get_settings
from app.db import build_engine, init_db
from app.llm.base import LLMAuthError
from app.llm.client import LLMClient, build_provider
from app.logging_config import configure_logging
from app.models import LLMCall, Repo, Task
from app.pipeline.analyzer import analyze_repository
from app.pipeline.orchestrator import PipelineOrchestrator
from app.pipeline.taxonomy import FEATURE_TAXONOMY
from app.pipeline.upstream import (
    UpstreamRepoError,
    prepare_upstream_checkout,
    verify_upstream_baseline,
)
from app.sandbox.base import BaseSandboxRunner
from app.sandbox.docker_runner import DockerSandboxRunner
from app.sandbox.local_runner import LocalIsolatedSandboxRunner
from app.variation.dedup import build_similarity_matrix
from app.variation.metrics import compute_diversity_score
from app.variation.novelty import build_upstream_knowledge
from app.variation.planner import CoveragePlanner


_PLACEHOLDER_KEY_MARKERS = (
    "your-api",
    "your_api",
    "your-openai",
    "your-gemini",
    "changeme",
    "placeholder",
    "replace-me",
    "replace_with",
    "insert_your",
    "sk-your",
)


def _is_placeholder_api_key(api_key: str) -> bool:
    """Return True if api_key looks like an unfilled .env.example template placeholder."""
    normalized = api_key.strip().lower()
    if not normalized:
        return True
    return any(marker in normalized for marker in _PLACEHOLDER_KEY_MARKERS)


def _resolve_sandbox_runner(sandbox_mode: str) -> tuple[BaseSandboxRunner, str]:
    docker_bin = shutil.which("docker")
    docker_ok = False
    if docker_bin:
        import subprocess

        probe = subprocess.run([docker_bin, "info"], capture_output=True, text=True, timeout=10)
        docker_ok = probe.returncode == 0

    if sandbox_mode == "docker":
        if not docker_ok:
            raise UpstreamRepoError(
                "Docker daemon is not running or docker CLI is missing (--sandbox docker). "
                "Start Docker Desktop or use '--sandbox auto'."
            )
        return DockerSandboxRunner(), "docker"
    if sandbox_mode == "local":
        return LocalIsolatedSandboxRunner(), "local_isolated"
    if docker_ok:
        return DockerSandboxRunner(), "docker"
    return LocalIsolatedSandboxRunner(), "local_isolated"


def _write_llm_audit_jsonl(session: Session, run_id: str, out_file: Path) -> int:
    rows = session.exec(select(LLMCall).where(LLMCall.run_id == run_id).order_by(LLMCall.id)).all()
    lines = [
        json.dumps(
            {
                "run_id": r.run_id,
                "task_id": r.task_id,
                "stage": r.stage,
                "provider": r.provider,
                "model": r.model,
                "prompt_hash": r.prompt_hash,
                "seed": r.seed,
                "input_tokens": r.input_tokens,
                "output_tokens": r.output_tokens,
                "cost_usd": r.cost_usd,
                "cache_hit": r.cache_hit,
                "success": r.success,
            }
        )
        for r in rows
    ]
    out_file.write_text(("\n".join(lines) + "\n") if lines else "", encoding="utf-8")
    return len(lines)


def _export_batch_diversity_report(tasks: list[Task]) -> dict[str, Any]:
    validated = [t for t in tasks if t.curation_status == "validated"]
    sim_items: list[tuple[str, str, str, str]] = []
    div_rows: list[dict[str, Any]] = []
    for t in validated:
        p = Path(t.package_dir) if t.package_dir else None
        req = (p / "instruction.md").read_text(encoding="utf-8") if p and (p / "instruction.md").is_file() else t.title
        patch = (
            (p / "solution" / "solution.patch").read_text(encoding="utf-8")
            if p and (p / "solution" / "solution.patch").is_file()
            else ""
        )
        mod = ""
        try:
            toml_path = p / "task.toml" if p else None
            if toml_path and toml_path.is_file():
                import tomllib

                meta = tomllib.loads(toml_path.read_text(encoding="utf-8")).get("metadata", {})
                mods = meta.get("target_modules") or []
                mod = str(mods[0]) if mods else ""
        except Exception:
            mod = ""
        sim_items.append((t.id, t.title, req, patch))
        div_rows.append(
            {
                "id": t.id,
                "feature_category": t.feature_category,
                "difficulty": t.difficulty,
                "variation_tags": {"code_area": mod},
            }
        )
    sim_matrix = build_similarity_matrix(sim_items)
    diversity = compute_diversity_score(div_rows, similarity_matrix=sim_matrix["matrix"])
    return {"diversity": diversity, "similarity": sim_matrix}


def _sync_env_api_keys() -> None:
    """Populate LLM_API_KEY from standard provider env vars (OPENAI_API_KEY / GEMINI_API_KEY) if unset."""
    if not os.environ.get("LLM_API_KEY"):
        provider = os.environ.get("LLM_PROVIDER", "openai").strip().lower()
        if provider == "openai" and os.environ.get("OPENAI_API_KEY"):
            os.environ["LLM_API_KEY"] = os.environ["OPENAI_API_KEY"]
        elif provider == "gemini" and os.environ.get("GEMINI_API_KEY"):
            os.environ["LLM_API_KEY"] = os.environ["GEMINI_API_KEY"]


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m taskforge",
        description="TaskForge: Harbor-compliant Track 1 Coding Task Factory",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    gen = sub.add_parser("generate", help="Generate N distinct Harbor tasks from an allowed upstream repository")
    gen.add_argument("--repo", required=True, help="Allowed upstream repo (e.g. click or pallets/click)")
    gen.add_argument("--commit", required=True, help="Full 40-character upstream git commit SHA (or exact release tag)")
    gen.add_argument("--count", type=int, default=5, help="Number of distinct Harbor tasks to produce (default: 5)")
    gen.add_argument("--seed", type=int, default=42, help="Deterministic generation seed (default: 42)")
    gen.add_argument("--out", "--out-dir", dest="out", type=Path, default=Path("./output"), help="Output directory")
    gen.add_argument("--provider", default=None, help="Override LLM_PROVIDER (openai, gemini, fake)")
    gen.add_argument("--model", default=None, help="Override LLM_MODEL")
    gen.add_argument("--sandbox", choices=("auto", "docker", "local"), default="auto", help="Sandbox execution backend")
    gen.add_argument("--flakiness-runs", type=int, default=3, help="Repeated validation runs for H5 determinism")
    gen.add_argument("--soft-gates", action="store_true", help="Run full S1-S6 quality gates during generation")
    gen.add_argument("--check-github-issues", action="store_true", help="Query GitHub issues/PRs during novelty check")
    gen.add_argument("--dry-run", action="store_true", help="Verify repo, baseline, and plan without calling LLM generation")
    gen.add_argument("--resume", action="store_true", help="Reuse valid already-generated Harbor folders in --out")
    gen.add_argument("--cache-dir", type=Path, default=None, help="Override upstream git clone cache directory")
    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for TaskForge Harbor pipeline."""
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.command != "generate":
        parser.print_help()
        return 2

    if args.count < 1:
        print("ERROR: --count must be >= 1.", file=sys.stderr)
        return 2

    _sync_env_api_keys()
    settings = get_settings()
    updates: dict[str, Any] = {}
    if args.provider:
        updates["llm_provider"] = args.provider
    if args.model:
        updates["llm_model"] = args.model
    if updates:
        settings = settings.model_copy(update=updates)

    configure_logging(settings.log_level)

    if not args.dry_run and settings.llm_provider.lower().strip() in ("openai", "gemini"):
        if _is_placeholder_api_key(settings.llm_api_key):
            print(
                f"ERROR: LLM_API_KEY (or provider key env var) is missing or holds a placeholder value for provider "
                f"'{settings.llm_provider}'. Export a valid LLM_API_KEY in your environment (or .env) or use "
                "'--provider fake' for offline tests.",
                file=sys.stderr,
            )
            return 2

    try:
        checkout = prepare_upstream_checkout(args.repo, args.commit, cache_root=args.cache_dir)
        baseline_cache = (args.cache_dir.parent / "baselines") if args.cache_dir else None
        baseline = verify_upstream_baseline(checkout, sandbox_mode=args.sandbox, cache_dir=baseline_cache)
        sandbox_runner, sbx_mode = _resolve_sandbox_runner(args.sandbox)
    except UpstreamRepoError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    out_dir = args.out.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "baseline.json").write_text(baseline.model_dump_json(indent=2) + "\n", encoding="utf-8")

    repo_map = analyze_repository(
        checkout.repo_dir,
        repo_name=checkout.spec.slug,
        language=checkout.spec.language,
        framework=checkout.spec.framework,
    )
    repo_map_dict = repo_map.model_dump()
    knowledge = build_upstream_knowledge(checkout.repo_dir, repo_map_dict)
    cat_pool = [c.id for c in FEATURE_TAXONOMY]
    planner = CoveragePlanner(repo_map_dict, allowed_categories=cat_pool)

    if args.dry_run:
        planned = []
        for idx in range(args.count):
            t_seed = args.seed + idx
            cell = planner.pick_next(t_seed)
            planner.record_task(category=cell.category, module=cell.target_module, difficulty=cell.target_difficulty)
            planned.append(
                {
                    "seed": t_seed,
                    "category": cell.category,
                    "target_module": cell.target_module,
                    "target_difficulty": cell.target_difficulty,
                    "requirement_style": cell.requirement_style,
                    "test_style": cell.test_style,
                }
            )
        dry_report = {
            "mode": "dry_run",
            "repo": checkout.spec.full_name,
            "base_commit": checkout.base_commit,
            "release_tag": checkout.release_tag,
            "baseline_test_count": baseline.baseline_test_count,
            "baseline_verified_in_docker": baseline.verified_in_docker,
            "sandbox_mode": sbx_mode,
            "provider": settings.llm_provider,
            "model": settings.llm_model,
            "upstream_symbols_indexed": len(knowledge.get("symbols", [])),
            "planned_slots": planned,
        }
        (out_dir / "dry_run_plan.json").write_text(json.dumps(dry_report, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(dry_report, indent=2))
        return 0

    db_url = f"sqlite:///{(out_dir / '.taskforge_run.db').as_posix()}"
    engine = init_db(build_engine(db_url))
    upstream_meta = {
        "full_name": checkout.spec.full_name,
        "url": checkout.spec.url,
        "release_tag": checkout.release_tag,
        "license": checkout.spec.license,
        "pass_to_pass_ids": baseline.pass_to_pass_ids,
        "baseline_test_count": baseline.baseline_test_count,
        "check_github_issues": args.check_github_issues,
    }

    with Session(engine) as session:
        repo_row = session.exec(
            select(Repo).where(Repo.name == checkout.spec.slug, Repo.base_commit == checkout.base_commit)
        ).first()
        if repo_row is None:
            repo_id = f"repo-{hashlib.sha256(f'{checkout.spec.full_name}:{checkout.base_commit}'.encode()).hexdigest()[:8]}"
            repo_row = Repo(
                id=repo_id,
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
            session.add(repo_row)
            session.commit()
            session.refresh(repo_row)

        provider = build_provider(settings)
        llm = LLMClient(provider, session, settings)
        orchestrator = PipelineOrchestrator(
            session=session,
            llm=llm,
            sandbox=sandbox_runner,
            settings=settings,
        )
        try:
            run, tasks = orchestrator.generate_batch(
                repo_row,
                count=args.count,
                seed=args.seed,
                categories=cat_pool,
                flakiness_runs=args.flakiness_runs,
                tasks_root=out_dir,
                planner_mode="coverage",
                deduplicate=True,
                run_soft_gates=args.soft_gates,
                export_format="harbor",
                upstream_meta=upstream_meta,
                resume=args.resume,
            )
        except LLMAuthError as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            engine.dispose()
            return 2
        audit_count = _write_llm_audit_jsonl(session, run.id, out_dir / "llm_audit.jsonl")
        validated = [t for t in tasks if t.curation_status == "validated"]
        diversity_bundle = _export_batch_diversity_report(tasks)
        manifest = {
            "run_id": run.id,
            "repo": checkout.spec.full_name,
            "base_commit": checkout.base_commit,
            "release_tag": checkout.release_tag,
            "seed": args.seed,
            "requested_count": args.count,
            "validated_count": len(validated),
            "sandbox_mode": sbx_mode,
            "baseline_verified_in_docker": baseline.verified_in_docker,
            "baseline_test_count": baseline.baseline_test_count,
            "baseline_runtime_sec": baseline.runtime_sec,
            "provider": settings.llm_provider,
            "model": settings.llm_model,
            "llm_calls_logged": audit_count,
            "total_cost_usd": run.total_cost_usd,
            "total_tokens": run.total_tokens,
            "diversity": diversity_bundle["diversity"],
            "similarity_matrix": diversity_bundle["similarity"],
            "tasks": [
                {
                    "task_id": t.id,
                    "title": t.title,
                    "category": t.feature_category,
                    "difficulty": t.difficulty,
                    "seed": t.seed,
                    "status": t.curation_status,
                    "package_dir": t.package_dir,
                    "rejection_reason": t.rejection_reason,
                }
                for t in tasks
            ],
        }
        (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

        print(
            f"Run {run.id} completed ({sbx_mode}): {len(validated)}/{args.count} validated "
            f"| diversity={diversity_bundle['diversity']['diversity_score']} "
            f"| cost=${run.total_cost_usd:.4f} | out={out_dir}"
        )
        for item in manifest["tasks"]:
            if item["status"] == "validated":
                print(f" + {item['task_id']} [{item['category']}, d={item['difficulty']}] -> {item['package_dir']}")
            else:
                print(f" - {item['task_id']} [{item['status']}] reason={item['rejection_reason']}")
        ok_count = len(validated)
    engine.dispose()

    return 0 if ok_count >= args.count else 1


if __name__ == "__main__":
    raise SystemExit(main())
