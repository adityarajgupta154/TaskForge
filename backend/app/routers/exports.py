"""Export endpoints: single/batch ZIP, SWE-bench JSONL, and 10-section Evidence Pack."""

import io
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import PlainTextResponse, StreamingResponse
from sqlmodel import Session, select

from app.db import get_session
from app.models import Task
from app.schemas import BatchZipRequest
from app.services.exporter import (
    build_batch_zip_bytes,
    build_jsonl_export,
    build_task_zip_bytes,
    generate_evidence_pack_markdown,
)

router = APIRouter(prefix="/exports", tags=["exports"])


@router.get("/tasks/{task_id}/zip")
def export_single_task_zip(task_id: str, session: Session = Depends(get_session)) -> StreamingResponse:
    """Download a single task package as a self-contained ZIP archive."""
    task = session.get(Task, task_id)
    if task is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Task '{task_id}' not found.")
    data = build_task_zip_bytes(task)
    return StreamingResponse(
        io.BytesIO(data),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{task_id}.zip"'},
    )


@router.post("/batch/zip")
def export_batch_zip(payload: BatchZipRequest, session: Session = Depends(get_session)) -> StreamingResponse:
    """Download multiple tasks as a single ZIP archive."""
    stmt = select(Task)
    if payload.repo_id:
        stmt = stmt.where(Task.repo_id == payload.repo_id)
    if payload.status:
        stmt = stmt.where(Task.curation_status == payload.status)
    tasks = list(session.exec(stmt).all())
    if payload.task_ids is not None:
        id_set = set(payload.task_ids)
        tasks = [t for t in tasks if t.id in id_set]
    if not tasks:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No matching tasks to export.")

    data = build_batch_zip_bytes(tasks)
    return StreamingResponse(
        io.BytesIO(data),
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="taskforge_batch.zip"'},
    )


@router.get("/jsonl")
def export_jsonl_endpoint(
    repo_id: Optional[str] = Query(default=None),
    status_filter: Optional[str] = Query(default="validated", alias="status"),
    session: Session = Depends(get_session),
) -> PlainTextResponse:
    """Export tasks in SWE-bench-compatible JSONL format."""
    stmt = select(Task)
    if repo_id:
        stmt = stmt.where(Task.repo_id == repo_id)
    if status_filter and status_filter != "all":
        stmt = stmt.where(Task.curation_status == status_filter)
    tasks = list(session.exec(stmt.order_by(Task.created_at)).all())
    body = build_jsonl_export(session, tasks)
    return PlainTextResponse(
        content=body,
        media_type="application/x-ndjson",
        headers={"Content-Disposition": 'attachment; filename="taskforge_tasks.jsonl"'},
    )


@router.get("/evidence-pack")
def export_evidence_pack_endpoint(session: Session = Depends(get_session)) -> PlainTextResponse:
    """Generate and download the 10-section Markdown Evidence Pack report."""
    report_md = generate_evidence_pack_markdown(session)
    return PlainTextResponse(
        content=report_md,
        media_type="text/markdown",
        headers={"Content-Disposition": 'attachment; filename="evidence_pack.md"'},
    )
