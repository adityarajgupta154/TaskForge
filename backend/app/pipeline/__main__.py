"""Legacy CLI compatibility entrypoint (canonical Track 1 CLI is `python -m taskforge`)."""

import argparse
import sys
from pathlib import Path
from sqlmodel import Session, select

from app.config import get_settings
from app.db import build_engine, init_db
from app.llm.client import LLMClient, build_provider
from app.logging_config import configure_logging
from app.models import Repo
from app.pipeline.ingestion import ingest_repository
from app.pipeline.orchestrator import PipelineOrchestrator
from app.sandbox.docker_runner import DockerSandboxRunner
from app.schemas import RepoCreateRequest


def main(argv: list[str] | None = None) -> int:
    """Run batch task generation from the command line."""
    parser = argparse.ArgumentParser(prog="app.pipeline", description="TaskForge generation pipeline CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    gen = sub.add_parser("generate", help="Generate and validate a batch of coding tasks")
    gen.add_argument("--repo", required=True, help="Sample repo name or ingested repo ID")
    gen.add_argument("--count", type=int, default=3, help="Number of tasks to generate")
    gen.add_argument("--seed", type=int, default=42, help="Base deterministic seed")
    gen.add_argument("--provider", default=None, help="Override LLM_PROVIDER (e.g. openai, gemini, fake)")
    gen.add_argument("--flakiness-runs", type=int, default=None, help="Override H5 flakiness run count")
    gen.add_argument("--out-dir", type=Path, default=None, help="Output tasks directory")
    args = parser.parse_args(argv)

    settings = get_settings()
    if args.provider:
        settings = settings.model_copy(update={"llm_provider": args.provider})
    configure_logging(settings.log_level)

    out_dir = args.out_dir
    if out_dir is None:
        root_tasks = Path(__file__).resolve().parents[3] / "tasks"
        out_dir = settings.tasks_dir if settings.tasks_dir.exists() else root_tasks

    engine = init_db(build_engine(settings.database_url))
    with Session(engine) as session:
        repo = session.exec(
            select(Repo).where((Repo.name == args.repo) | (Repo.id == args.repo))
        ).first()
        if repo is None:
            repo = ingest_repository(
                session,
                RepoCreateRequest(source_type="sample", source_uri=args.repo, run_baseline=False),
                settings=settings,
            )

        provider = build_provider(settings)
        llm = LLMClient(provider, session, settings)
        orchestrator = PipelineOrchestrator(
            session=session,
            llm=llm,
            sandbox=DockerSandboxRunner(),
            settings=settings,
        )
        run, tasks = orchestrator.generate_batch(
            repo,
            count=args.count,
            seed=args.seed,
            flakiness_runs=args.flakiness_runs,
            tasks_root=out_dir,
        )

    validated = sum(1 for t in tasks if t.curation_status == "validated")
    print(f"Run {run.id} completed: {validated}/{len(tasks)} validated | cost=${run.total_cost_usd:.4f}")
    for task in tasks:
        print(f" - {task.id} [{task.curation_status}] ({task.feature_category}, d={task.difficulty}) -> {task.package_dir}")
        if task.rejection_reason:
            print(f"   reason: {task.rejection_reason}")
    return 0 if validated > 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
