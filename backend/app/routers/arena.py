"""Solver Arena API endpoints: run solver, grade pasted diff, list runs, and leaderboard."""

import json
from typing import Any, Callable, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlmodel import Session, select

from app.config import Settings, get_settings
from app.db import get_session
from app.llm.client import LLMClient
from app.models import ArenaRun, Task
from app.routers.repos import get_sandbox_runner
from app.sandbox.base import BaseSandboxRunner
from app.services.arena import compute_leaderboard, grade_pasted_diff, run_arena_model

router = APIRouter(prefix="/arena", tags=["arena"])


def get_arena_llm_factory() -> Optional[Callable[[Session, Settings], LLMClient]]:
    """Optional dependency returning an LLMClient factory for Arena runs."""
    return None


class ArenaRunRequest(BaseModel):
    """Launch an AI model against a task in the Solver Arena."""

    task_id: str
    model: str = Field(min_length=1, max_length=120)
    k_attempts: int = Field(default=1, ge=1, le=5)


class ArenaGradeDiffRequest(BaseModel):
    """Submit a custom unified diff patch for hidden-test grading (FR-20)."""

    task_id: str
    patch_text: str = Field(min_length=1)
    label: str = Field(default="manual-diff", max_length=80)


def _serialize_arena_run(row: ArenaRun, *, task_title: str = "") -> dict[str, Any]:
    return {
        "id": row.id,
        "task_id": row.task_id,
        "task_title": task_title,
        "repo_id": row.repo_id,
        "model": row.model,
        "mode": row.mode,
        "k_attempts": row.k_attempts,
        "passes_count": row.passes_count,
        "passed": row.passed,
        "pass_at_1": row.pass_at_1,
        "pass_at_k": row.pass_at_k,
        "duration_sec": row.duration_sec,
        "input_tokens": row.input_tokens,
        "output_tokens": row.output_tokens,
        "cost_usd": row.cost_usd,
        "patch_text": row.patch_text,
        "steps": json.loads(row.steps_json or "[]"),
        "test_results": json.loads(row.test_results_json or "{}"),
        "error_message": row.error_message,
        "created_at": row.created_at.isoformat(),
    }


@router.post("/run", status_code=status.HTTP_201_CREATED)
def run_arena_endpoint(
    payload: ArenaRunRequest,
    session: Session = Depends(get_session),
    runner: BaseSandboxRunner = Depends(get_sandbox_runner),
    llm_factory: Optional[Callable[[Session, Settings], LLMClient]] = Depends(get_arena_llm_factory),
) -> dict[str, Any]:
    """Run a configured AI model against task repo_base and grade with hidden tests."""
    task = session.get(Task, payload.task_id)
    if task is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Task '{payload.task_id}' not found.")
    try:
        run_row = run_arena_model(
            session,
            task=task,
            model=payload.model,
            k_attempts=payload.k_attempts,
            settings=get_settings(),
            runner=runner,
            llm_factory=llm_factory,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return _serialize_arena_run(run_row, task_title=task.title)


@router.post("/grade-diff", status_code=status.HTTP_201_CREATED)
def grade_diff_endpoint(
    payload: ArenaGradeDiffRequest,
    session: Session = Depends(get_session),
    runner: BaseSandboxRunner = Depends(get_sandbox_runner),
) -> dict[str, Any]:
    """Grade a pasted solution diff inside sandbox against hidden tests."""
    task = session.get(Task, payload.task_id)
    if task is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Task '{payload.task_id}' not found.")
    try:
        run_row = grade_pasted_diff(
            session,
            task=task,
            patch_text=payload.patch_text,
            label=payload.label,
            settings=get_settings(),
            runner=runner,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return _serialize_arena_run(run_row, task_title=task.title)


@router.get("/runs")
def list_arena_runs_endpoint(
    task_id: Optional[str] = Query(default=None),
    model: Optional[str] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    session: Session = Depends(get_session),
) -> list[dict[str, Any]]:
    """List recorded Solver Arena evaluation runs."""
    stmt = select(ArenaRun)
    if task_id:
        stmt = stmt.where(ArenaRun.task_id == task_id)
    if model:
        stmt = stmt.where(ArenaRun.model == model)
    rows = session.exec(stmt.order_by(ArenaRun.created_at.desc())).all()[:limit]
    titles = {t.id: t.title for t in session.exec(select(Task)).all()}
    return [_serialize_arena_run(r, task_title=titles.get(r.task_id, "")) for r in rows]


@router.get("/runs/{run_id}")
def get_arena_run_endpoint(run_id: str, session: Session = Depends(get_session)) -> dict[str, Any]:
    """Get details for a single Solver Arena run."""
    row = session.get(ArenaRun, run_id)
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Arena run '{run_id}' not found.")
    task = session.get(Task, row.task_id)
    return _serialize_arena_run(row, task_title=task.title if task else "")


@router.get("/leaderboard")
def get_arena_leaderboard_endpoint(
    include_manual: bool = Query(default=False),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    """Return model pass@1 leaderboard broken down by category and difficulty."""
    return compute_leaderboard(session, include_manual=include_manual)
