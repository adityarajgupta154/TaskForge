"""Background run execution manager with concurrency, cancel, resume, and SSE event bus."""

import json
import queue
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Literal, Optional
from sqlalchemy.engine import Engine
from sqlmodel import Session, select

from app.config import Settings, get_settings
from app.db import build_engine
from app.llm.client import LLMClient, build_provider
from app.logging_config import get_logger
from app.models import Repo, Run, RunLog, Task
from app.pipeline.orchestrator import PipelineOrchestrator
from app.pipeline.taxonomy import FEATURE_TAXONOMY
from app.sandbox.base import BaseSandboxRunner
from app.sandbox.docker_runner import DockerSandboxRunner
from app.variation.planner import CoveragePlanner, plan_from_seed

logger = get_logger(__name__)


class RunEventBus:
    """Thread-safe pub/sub broker pushing RunLog events to active SSE subscribers."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._subscribers: dict[str, list[queue.Queue[dict[str, Any]]]] = {}

    def subscribe(self, run_id: str) -> queue.Queue[dict[str, Any]]:
        q: queue.Queue[dict[str, Any]] = queue.Queue()
        with self._lock:
            self._subscribers.setdefault(run_id, []).append(q)
        return q

    def unsubscribe(self, run_id: str, q: queue.Queue[dict[str, Any]]) -> None:
        with self._lock:
            subs = self._subscribers.get(run_id, [])
            if q in subs:
                subs.remove(q)

    def publish(self, run_id: str, event: dict[str, Any]) -> None:
        with self._lock:
            subs = list(self._subscribers.get(run_id, []))
        for q in subs:
            q.put(event)


EVENT_BUS = RunEventBus()


def emit_run_event(
    session: Session,
    *,
    run_id: str,
    event_type: str,
    message: str,
    level: str = "info",
    task_id: str | None = None,
    stage: str = "",
    payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Persist a RunLog row and broadcast it to any active SSE subscribers."""
    payload_dict = payload or {}
    row = RunLog(
        run_id=run_id,
        task_id=task_id,
        level=level,
        event_type=event_type,
        stage=stage,
        message=message,
        payload_json=json.dumps(payload_dict),
    )
    session.add(row)
    session.commit()
    session.refresh(row)

    event = {
        "id": row.id,
        "run_id": run_id,
        "task_id": task_id,
        "level": level,
        "event_type": event_type,
        "stage": stage,
        "message": message,
        "payload": payload_dict,
        "created_at": row.created_at.isoformat(),
    }
    EVENT_BUS.publish(run_id, event)
    return event


def compute_run_counters(session: Session, run_id: str) -> dict[str, int]:
    """Summarize task statuses for a run."""
    tasks = session.exec(select(Task).where(Task.run_id == run_id)).all()
    return {
        "total": len(tasks),
        "validated": sum(1 for t in tasks if t.curation_status == "validated"),
        "rejected": sum(1 for t in tasks if t.curation_status == "rejected"),
        "needs_review": sum(1 for t in tasks if t.curation_status == "needs_review"),
        "repairing": sum(1 for t in tasks if t.pipeline_state == "repairing"),
        "running": sum(1 for t in tasks if t.curation_status == "running"),
    }


class RunManager:
    """Manages asynchronous background runs with configurable concurrency, cancel, and resume."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._cancel_flags: dict[str, threading.Event] = {}
        self._threads: dict[str, threading.Thread] = {}

    def is_cancelled(self, run_id: str) -> bool:
        with self._lock:
            flag = self._cancel_flags.get(run_id)
            return flag.is_set() if flag else False

    def cancel_run(self, session: Session, run_id: str) -> Run:
        """Mark a run cancelled so no further tasks are started."""
        with self._lock:
            flag = self._cancel_flags.setdefault(run_id, threading.Event())
            flag.set()

        run = session.get(Run, run_id)
        if run is None:
            raise KeyError(run_id)
        run.is_cancelled = True
        if run.status in ("queued", "running"):
            run.status = "cancelled"
            run.finished_at = datetime.now(timezone.utc)
        session.add(run)
        session.commit()
        session.refresh(run)

        emit_run_event(
            session,
            run_id=run_id,
            event_type="log",
            level="warn",
            stage="cancelled",
            message=f"Run {run_id} cancelled by user.",
        )
        emit_run_event(
            session,
            run_id=run_id,
            event_type="done",
            stage="cancelled",
            message="Run ended (cancelled).",
            payload={"status": run.status, "counters": compute_run_counters(session, run_id)},
        )
        return run

    def start_run(
        self,
        *,
        run_id: str,
        engine: Engine,
        settings: Settings | None = None,
        llm_factory: Callable[[Session, Settings], LLMClient] | None = None,
        sandbox_factory: Callable[[], BaseSandboxRunner] | None = None,
        tasks_root: Path | None = None,
        async_exec: bool = True,
    ) -> None:
        """Launch or resume a generation run in a background worker thread."""
        with self._lock:
            flag = threading.Event()
            self._cancel_flags[run_id] = flag

        def _worker() -> None:
            cfg = settings or get_settings()
            self._execute_run(
                run_id=run_id,
                engine=engine,
                settings=cfg,
                cancel_flag=flag,
                llm_factory=llm_factory,
                sandbox_factory=sandbox_factory,
                tasks_root=tasks_root or cfg.tasks_dir,
            )

        if async_exec:
            t = threading.Thread(target=_worker, name=f"taskforge-{run_id}", daemon=True)
            with self._lock:
                self._threads[run_id] = t
            t.start()
        else:
            _worker()

    def _execute_run(
        self,
        *,
        run_id: str,
        engine: Engine,
        settings: Settings,
        cancel_flag: threading.Event,
        llm_factory: Callable[[Session, Settings], LLMClient] | None,
        sandbox_factory: Callable[[], BaseSandboxRunner] | None,
        tasks_root: Path,
    ) -> None:
        with Session(engine) as session:
            run = session.get(Run, run_id)
            if run is None:
                return
            repo = session.get(Repo, run.repo_id)
            if repo is None:
                run.status = "failed"
                session.add(run)
                session.commit()
                return

            run.status = "running"
            run.is_cancelled = False
            run.started_at = run.started_at or datetime.now(timezone.utc)
            session.add(run)
            session.commit()

            existing_tasks = session.exec(select(Task).where(Task.run_id == run_id)).all()
            remaining = max(0, run.target_count - len(existing_tasks))
            start_idx = len(existing_tasks)

            emit_run_event(
                session,
                run_id=run_id,
                event_type="log",
                stage="init",
                message=f"Starting run {run_id}: {remaining} task(s) remaining (concurrency={run.concurrency}).",
            )

            repo_map = json.loads(repo.repo_map_json or "{}")
            cat_pool = json.loads(run.categories_json or "[]") or [c.id for c in FEATURE_TAXONOMY]
            planner = CoveragePlanner(repo_map, allowed_categories=cat_pool)
            for t in existing_tasks:
                planner.record_task(category=t.feature_category, module="", difficulty=t.difficulty)

            plans = []
            for offset in range(remaining):
                idx = start_idx + offset
                t_seed = run.seed + idx
                if run.planner_mode == "seeded":
                    plan = plan_from_seed(
                        t_seed,
                        repo_map,
                        allowed_categories=cat_pool,
                        difficulty_min=run.difficulty_min,
                        difficulty_max=run.difficulty_max,
                    )
                else:
                    plan = planner.pick_next(t_seed)
                    planner.record_task(category=plan.category, module=plan.target_module, difficulty=plan.target_difficulty)
                plans.append(plan)

        # Run tasks using bounded ThreadPoolExecutor with isolated DB sessions per worker
        def _run_one(plan) -> None:
            if cancel_flag.is_set():
                return
            with Session(engine) as worker_sess:
                worker_run = worker_sess.get(Run, run_id)
                worker_repo = worker_sess.get(Repo, repo.id)
                if worker_run is None or worker_repo is None or worker_run.is_cancelled:
                    return

                llm = (
                    llm_factory(worker_sess, settings)
                    if llm_factory is not None
                    else LLMClient(build_provider(settings), worker_sess, settings)
                )
                sandbox = sandbox_factory() if sandbox_factory is not None else DockerSandboxRunner()
                orch = PipelineOrchestrator(session=worker_sess, llm=llm, sandbox=sandbox, settings=settings)

                task_id = f"{worker_repo.name}-s{plan.seed}-{uuid.uuid4().hex[:6]}"
                task = Task(
                    id=task_id,
                    run_id=run_id,
                    repo_id=worker_repo.id,
                    base_commit=worker_repo.base_commit,
                    feature_category=plan.category,
                    difficulty=plan.target_difficulty,
                    requirement_style=plan.requirement_style,
                    test_style=plan.test_style,
                    seed=plan.seed,
                    generator_model=settings.llm_model,
                    pipeline_stage="queued",
                    pipeline_state="running",
                    curation_status="running",
                    languages_json=json.dumps([worker_repo.language]),
                )
                worker_sess.add(task)
                worker_sess.commit()

                emit_run_event(
                    worker_sess,
                    run_id=run_id,
                    task_id=task_id,
                    event_type="stage_change",
                    stage="ideating",
                    message=f"Task {task_id} started ({plan.category}, seed={plan.seed}).",
                )
                t0 = time.monotonic()
                try:
                    prior_validated = worker_sess.exec(
                        select(Task).where(Task.repo_id == worker_repo.id, Task.curation_status == "validated")
                    ).all()
                    existing_titles = [pt.title for pt in prior_validated if pt.title]
                    existing_artifacts: list[tuple[str, str, str]] = []
                    for pt in prior_validated:
                        p_dir = Path(pt.package_dir) if pt.package_dir else None
                        if p_dir and (p_dir / "requirements.md").is_file() and (p_dir / "reference_solution.patch").is_file():
                            existing_artifacts.append(
                                (
                                    pt.id,
                                    (p_dir / "requirements.md").read_text(encoding="utf-8"),
                                    (p_dir / "reference_solution.patch").read_text(encoding="utf-8"),
                                )
                            )
                    done_task = orch._run_single_task(
                        task=task,
                        run=worker_run,
                        repo=worker_repo,
                        repo_dir=Path(worker_repo.local_path),
                        repo_map=json.loads(worker_repo.repo_map_json or "{}"),
                        target_module=plan.target_module,
                        target_difficulty=plan.target_difficulty,
                        existing_titles=existing_titles,
                        existing_artifacts=existing_artifacts,
                        flakiness_runs=settings.flakiness_runs,
                        out_root=tasks_root,
                        run_soft_gates=worker_run.run_soft_gates,
                    )
                    done_task.duration_sec = round(time.monotonic() - t0, 3)
                    worker_sess.add(done_task)
                    worker_sess.commit()
                    emit_run_event(
                        worker_sess,
                        run_id=run_id,
                        task_id=task_id,
                        event_type="gate_result",
                        stage=done_task.pipeline_stage,
                        message=f"Task {task_id} finished: {done_task.curation_status} (score={done_task.quality_score}).",
                        payload={"status": done_task.curation_status, "quality_score": done_task.quality_score},
                    )
                except Exception as exc:
                    task.pipeline_stage = "failed"
                    task.pipeline_state = "failed"
                    task.curation_status = "rejected"
                    task.rejection_reason = str(exc)[:500]
                    task.duration_sec = round(time.monotonic() - t0, 3)
                    worker_sess.add(task)
                    worker_sess.commit()
                    emit_run_event(
                        worker_sess,
                        run_id=run_id,
                        task_id=task_id,
                        event_type="log",
                        level="error",
                        stage="failed",
                        message=f"Task {task_id} failed: {exc}",
                    )
                emit_run_event(
                    worker_sess,
                    run_id=run_id,
                    event_type="counters",
                    stage="progress",
                    message="Counters updated",
                    payload=compute_run_counters(worker_sess, run_id),
                )

        max_workers = max(1, min(8, run.concurrency if plans else 1))
        if plans:
            with ThreadPoolExecutor(max_workers=max_workers) as pool:
                list(pool.map(_run_one, plans))

        with Session(engine) as final_sess:
            final_run = final_sess.get(Run, run_id)
            if final_run is not None:
                if cancel_flag.is_set() or final_run.is_cancelled:
                    final_run.status = "cancelled"
                else:
                    final_run.status = "completed"
                final_run.finished_at = datetime.now(timezone.utc)
                final_sess.add(final_run)
                final_sess.commit()
                emit_run_event(
                    final_sess,
                    run_id=run_id,
                    event_type="done",
                    stage=final_run.status,
                    message=f"Run {run_id} {final_run.status}.",
                    payload={"status": final_run.status, "counters": compute_run_counters(final_sess, run_id)},
                )


RUN_MANAGER = RunManager()
