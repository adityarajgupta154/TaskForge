"""Generation runs REST and SSE streaming endpoints."""

import json
import queue
import uuid
from typing import Any, Callable, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from sqlalchemy.engine import Engine
from sqlmodel import Session, select

from app.config import Settings, get_settings
from app.db import build_engine, get_session
from app.llm.client import LLMClient, build_provider
from app.models import Repo, Run, RunLog
from app.sandbox.base import BaseSandboxRunner
from app.sandbox.docker_runner import DockerSandboxRunner
from app.schemas import RunCreateRequest, RunResponse
from app.services.run_manager import EVENT_BUS, RUN_MANAGER, compute_run_counters

router = APIRouter(prefix="/runs", tags=["runs"])


def get_run_engine(session: Session = Depends(get_session)) -> Engine:
    """Return SQLAlchemy engine bound to the active session."""
    return session.get_bind()


def get_llm_factory() -> Callable[[Session, Settings], LLMClient]:
    """Dependency returning LLMClient factory for background run workers."""
    return lambda sess, cfg: LLMClient(build_provider(cfg), sess, cfg)


def get_sandbox_factory() -> Callable[[], BaseSandboxRunner]:
    """Dependency returning SandboxRunner factory for background run workers."""
    return lambda: DockerSandboxRunner()


def _run_to_response(session: Session, run: Run) -> RunResponse:
    return RunResponse(
        id=run.id,
        repo_id=run.repo_id,
        seed=run.seed,
        target_count=run.target_count,
        difficulty_min=run.difficulty_min,
        difficulty_max=run.difficulty_max,
        categories=json.loads(run.categories_json or "[]"),
        planner_mode=run.planner_mode,
        concurrency=run.concurrency,
        status=run.status,
        budget_cap_usd=run.budget_cap_usd,
        total_cost_usd=run.total_cost_usd,
        total_tokens=run.total_tokens,
        counters=compute_run_counters(session, run.id),
        started_at=run.started_at,
        finished_at=run.finished_at,
        created_at=run.created_at,
    )


@router.post("", response_model=RunResponse, status_code=status.HTTP_201_CREATED)
def create_run_endpoint(
    payload: RunCreateRequest,
    session: Session = Depends(get_session),
    engine: Engine = Depends(get_run_engine),
    llm_factory: Callable[[Session, Settings], LLMClient] = Depends(get_llm_factory),
    sandbox_factory: Callable[[], BaseSandboxRunner] = Depends(get_sandbox_factory),
) -> RunResponse:
    """Start a new background batch task-generation run."""
    repo = session.get(Repo, payload.repo_id)
    if repo is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Repo '{payload.repo_id}' not found.")

    cfg = get_settings()
    run = Run(
        id=f"run-{uuid.uuid4().hex[:8]}",
        repo_id=repo.id,
        seed=payload.seed,
        target_count=payload.count,
        difficulty_min=payload.difficulty_min,
        difficulty_max=payload.difficulty_max,
        categories_json=json.dumps(payload.categories or []),
        planner_mode=payload.planner_mode,
        concurrency=payload.concurrency,
        run_soft_gates=payload.run_soft_gates,
        status="queued",
        budget_cap_usd=cfg.run_budget_cap_usd,
    )
    session.add(run)
    session.commit()
    session.refresh(run)

    RUN_MANAGER.start_run(
        run_id=run.id,
        engine=engine,
        settings=cfg,
        llm_factory=llm_factory,
        sandbox_factory=sandbox_factory,
    )
    return _run_to_response(session, run)


@router.get("", response_model=list[RunResponse])
def list_runs_endpoint(
    repo_id: Optional[str] = Query(default=None),
    status_filter: Optional[str] = Query(default=None, alias="status"),
    session: Session = Depends(get_session),
) -> list[RunResponse]:
    """List generation runs ordered newest first."""
    stmt = select(Run)
    if repo_id:
        stmt = stmt.where(Run.repo_id == repo_id)
    if status_filter:
        stmt = stmt.where(Run.status == status_filter)
    runs = session.exec(stmt.order_by(Run.created_at.desc())).all()
    return [_run_to_response(session, r) for r in runs]


@router.get("/{run_id}", response_model=RunResponse)
def get_run_endpoint(run_id: str, session: Session = Depends(get_session)) -> RunResponse:
    """Get status, spend, and task counters for a single generation run."""
    run = session.get(Run, run_id)
    if run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Run '{run_id}' not found.")
    return _run_to_response(session, run)


@router.post("/{run_id}/cancel", response_model=RunResponse)
def cancel_run_endpoint(run_id: str, session: Session = Depends(get_session)) -> RunResponse:
    """Cancel an active generation run."""
    try:
        run = RUN_MANAGER.cancel_run(session, run_id)
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Run '{run_id}' not found.") from exc
    return _run_to_response(session, run)


@router.post("/{run_id}/resume", response_model=RunResponse)
def resume_run_endpoint(
    run_id: str,
    session: Session = Depends(get_session),
    engine: Engine = Depends(get_run_engine),
    llm_factory: Callable[[Session, Settings], LLMClient] = Depends(get_llm_factory),
    sandbox_factory: Callable[[], BaseSandboxRunner] = Depends(get_sandbox_factory),
) -> RunResponse:
    """Resume a cancelled or incomplete run for remaining tasks."""
    run = session.get(Run, run_id)
    if run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Run '{run_id}' not found.")
    if run.status == "running":
        return _run_to_response(session, run)

    run.status = "queued"
    run.is_cancelled = False
    run.finished_at = None
    session.add(run)
    session.commit()
    session.refresh(run)

    RUN_MANAGER.start_run(
        run_id=run.id,
        engine=engine,
        settings=get_settings(),
        llm_factory=llm_factory,
        sandbox_factory=sandbox_factory,
    )
    return _run_to_response(session, run)


def _format_sse(event: dict[str, Any]) -> str:
    return f"id: {event.get('id', 0)}\nevent: {event.get('event_type', 'log')}\ndata: {json.dumps(event)}\n\n"


@router.get("/{run_id}/events")
def stream_run_events_endpoint(
    run_id: str,
    session: Session = Depends(get_session),
    engine: Engine = Depends(get_run_engine),
) -> StreamingResponse:
    """Stream live SSE events (stage changes, logs, gate results, counters) for a run."""
    run = session.get(Run, run_id)
    if run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Run '{run_id}' not found.")

    past_logs = session.exec(
        select(RunLog).where(RunLog.run_id == run_id).order_by(RunLog.id)
    ).all()
    initial_events = [
        {
            "id": row.id,
            "run_id": row.run_id,
            "task_id": row.task_id,
            "level": row.level,
            "event_type": row.event_type,
            "stage": row.stage,
            "message": row.message,
            "payload": json.loads(row.payload_json or "{}"),
            "created_at": row.created_at.isoformat(),
        }
        for row in past_logs
    ]
    terminal_already = run.status in ("completed", "cancelled", "failed")

    def _event_generator():
        seen_ids: set[int] = set()
        sent_done = False
        sub_q = EVENT_BUS.subscribe(run_id)
        try:
            for ev in initial_events:
                if ev.get("id") is not None:
                    seen_ids.add(int(ev["id"]))
                if ev.get("event_type") == "done":
                    sent_done = True
                yield _format_sse(ev)

            if terminal_already:
                if not sent_done:
                    yield _format_sse(
                        {
                            "id": 0,
                            "run_id": run_id,
                            "event_type": "done",
                            "stage": run.status,
                            "message": f"Run {run_id} {run.status}.",
                            "payload": {"status": run.status},
                        }
                    )
                return

            while not sent_done:
                try:
                    ev = sub_q.get(timeout=0.5)
                    ev_id = ev.get("id")
                    if ev_id is not None and int(ev_id) in seen_ids:
                        continue
                    if ev_id is not None:
                        seen_ids.add(int(ev_id))
                    yield _format_sse(ev)
                    if ev.get("event_type") == "done":
                        sent_done = True
                except queue.Empty:
                    with Session(engine) as poll_sess:
                        cur = poll_sess.get(Run, run_id)
                        if cur is not None and cur.status in ("completed", "cancelled", "failed"):
                            yield _format_sse(
                                {
                                    "id": 0,
                                    "run_id": run_id,
                                    "event_type": "done",
                                    "stage": cur.status,
                                    "message": f"Run {run_id} {cur.status}.",
                                    "payload": {"status": cur.status, "counters": compute_run_counters(poll_sess, run_id)},
                                }
                            )
                            break
        finally:
            EVENT_BUS.unsubscribe(run_id, sub_q)

    return StreamingResponse(
        _event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
