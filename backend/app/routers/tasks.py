"""Task library, detail inspection, curation, and live re-validation endpoints."""

import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from sqlmodel import Session, select

from app.config import get_settings
from app.db import get_session
from app.models import Attempt, GateResult, Task
from app.routers.repos import get_sandbox_runner
from app.sandbox.base import BaseSandboxRunner, SandboxConfig, SandboxError
from app.schemas import TaskDetailResponse, TaskPatchRequest, TaskSummaryResponse
from app.validation.gates import (
    BaselineHealthGate,
    DeterminismFlakinessGate,
    FailToPassGate,
    GateOutcome,
    IsolationGate,
    NoRegressionGate,
    PatchAppliesGate,
    ReferencePassesGate,
    TaskContext,
)
from app.validation.validator import Validator, _build_run_sh, _load_hidden_tests

router = APIRouter(prefix="/tasks", tags=["tasks"])


def _task_to_summary(session: Session, task: Task) -> TaskSummaryResponse:
    gates = session.exec(select(GateResult).where(GateResult.task_id == task.id)).all()
    return TaskSummaryResponse(
        id=task.id,
        run_id=task.run_id,
        repo_id=task.repo_id,
        title=task.title,
        feature_category=task.feature_category,
        difficulty=task.difficulty,
        curation_status=task.curation_status,
        pipeline_stage=task.pipeline_stage,
        pipeline_state=task.pipeline_state,
        quality_score=task.quality_score,
        estimated_files_touched=task.estimated_files_touched,
        similarity_max=task.similarity_max,
        is_demo=task.is_demo,
        metrics=json.loads(task.metrics_json or "{}"),
        gates={g.gate_code: g.passed for g in gates},
        created_at=task.created_at,
    )


def _task_to_detail(session: Session, task: Task) -> TaskDetailResponse:
    summary = _task_to_summary(session, task)
    pkg = Path(task.package_dir) if task.package_dir else None
    req_md = ""
    patch = ""
    hidden_tests: dict[str, str] = {}
    trace_mat: dict[str, Any] = {}
    val_report: dict[str, Any] = {}

    if pkg and pkg.is_dir():
        if (pkg / "requirements.md").is_file():
            req_md = (pkg / "requirements.md").read_text(encoding="utf-8")
        if (pkg / "reference_solution.patch").is_file():
            patch = (pkg / "reference_solution.patch").read_text(encoding="utf-8")
        if (pkg / "tests").is_dir():
            for tf in sorted((pkg / "tests").rglob("*.py")):
                hidden_tests[tf.relative_to(pkg).as_posix()] = tf.read_text(encoding="utf-8")
        if (pkg / "traceability.json").is_file():
            try:
                trace_mat = {"entries": json.loads((pkg / "traceability.json").read_text(encoding="utf-8"))}
            except json.JSONDecodeError:
                trace_mat = {}
        if (pkg / "validation_report.json").is_file():
            try:
                val_report = json.loads((pkg / "validation_report.json").read_text(encoding="utf-8"))
                if "traceability_matrix" in val_report:
                    trace_mat = val_report["traceability_matrix"]
            except json.JSONDecodeError:
                val_report = {}

    gate_rows = session.exec(select(GateResult).where(GateResult.task_id == task.id).order_by(GateResult.id)).all()
    attempt_rows = session.exec(select(Attempt).where(Attempt.task_id == task.id).order_by(Attempt.attempt_number)).all()

    return TaskDetailResponse(
        **summary.model_dump(),
        base_commit=task.base_commit,
        seed=task.seed,
        generator_model=task.generator_model,
        rejection_reason=task.rejection_reason,
        nearest_task_id=task.nearest_task_id,
        package_dir=task.package_dir,
        duration_sec=task.duration_sec,
        requirements_md=req_md,
        reference_patch=patch,
        hidden_tests=hidden_tests,
        traceability_matrix=trace_mat,
        validation_report=val_report,
        gate_results=[
            {
                "gate_code": g.gate_code,
                "gate_type": g.gate_type,
                "passed": g.passed,
                "score": g.score,
                "details": json.loads(g.details_json or "{}"),
                "log_excerpt": g.log_excerpt,
            }
            for g in gate_rows
        ],
        attempts=[
            {
                "attempt_number": a.attempt_number,
                "failed_stage": a.failed_stage,
                "repair_target": a.repair_target,
                "error_summary": a.error_summary,
                "duration_sec": a.duration_sec,
            }
            for a in attempt_rows
        ],
    )


@router.get("", response_model=list[TaskSummaryResponse])
def list_tasks_endpoint(
    repo_id: Optional[str] = Query(default=None),
    category: Optional[str] = Query(default=None),
    difficulty: Optional[int] = Query(default=None, ge=1, le=5),
    status_filter: Optional[str] = Query(default=None, alias="status"),
    is_demo: Optional[bool] = Query(default=None),
    q: Optional[str] = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    session: Session = Depends(get_session),
) -> list[TaskSummaryResponse]:
    """List tasks with filters for repo, category, difficulty, status, demo flag, and text search."""
    stmt = select(Task)
    if repo_id:
        stmt = stmt.where(Task.repo_id == repo_id)
    if category:
        stmt = stmt.where(Task.feature_category == category)
    if difficulty is not None:
        stmt = stmt.where(Task.difficulty == difficulty)
    if status_filter:
        stmt = stmt.where(Task.curation_status == status_filter)
    if is_demo is not None:
        stmt = stmt.where(Task.is_demo == is_demo)
    tasks = session.exec(stmt.order_by(Task.created_at.desc())).all()

    if q:
        q_low = q.strip().lower()
        tasks = [t for t in tasks if q_low in t.title.lower() or q_low in t.id.lower() or q_low in t.feature_category.lower()]

    sliced = tasks[offset : offset + limit]
    return [_task_to_summary(session, t) for t in sliced]


@router.get("/{task_id}", response_model=TaskDetailResponse)
def get_task_endpoint(task_id: str, session: Session = Depends(get_session)) -> TaskDetailResponse:
    """Return full task detail including spec, diff, hidden tests, gates, and attempts."""
    task = session.get(Task, task_id)
    if task is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Task '{task_id}' not found.")
    return _task_to_detail(session, task)


@router.post("/{task_id}/revalidate", response_model=TaskDetailResponse)
def revalidate_task_endpoint(
    task_id: str,
    session: Session = Depends(get_session),
    runner: BaseSandboxRunner = Depends(get_sandbox_runner),
) -> TaskDetailResponse:
    """Re-run all sandbox hard validation gates for a task package."""
    task = session.get(Task, task_id)
    if task is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Task '{task_id}' not found.")
    pkg_dir = Path(task.package_dir) if task.package_dir else None
    if pkg_dir is None or not (pkg_dir / "repo_base").is_dir():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Task '{task_id}' has no repo_base directory on disk to validate.",
        )

    cfg = get_settings()
    try:
        report = Validator(runner=runner).validate_task_dir(
            pkg_dir,
            flakiness_runs=cfg.flakiness_runs,
            sandbox_config=SandboxConfig(
                timeout_sec=cfg.sandbox_timeout_sec,
                memory_limit=cfg.sandbox_memory_limit,
                cpu_limit=cfg.sandbox_cpu_limit,
                random_seed=task.seed,
            ),
        )
    except SandboxError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc

    existing_gates = session.exec(select(GateResult).where(GateResult.task_id == task.id)).all()
    for row in existing_gates:
        session.delete(row)
    for g in report.gates:
        session.add(
            GateResult(
                task_id=task.id,
                gate_code=g.gate_code,
                gate_type=g.gate_type,
                passed=g.passed,
                details_json=json.dumps(g.details),
                log_excerpt=g.logs[:2000],
            )
        )
    task.curation_status = "validated" if report.passed else "rejected"
    task.rejection_reason = "" if report.passed else f"Re-validation failed at gate {report.failed_gate}"
    session.add(task)
    session.commit()
    session.refresh(task)
    return _task_to_detail(session, task)


@router.get("/{task_id}/revalidate/stream")
def stream_revalidate_task_endpoint(
    task_id: str,
    session: Session = Depends(get_session),
    runner: BaseSandboxRunner = Depends(get_sandbox_runner),
) -> StreamingResponse:
    """Stream live gate-by-gate re-validation results over SSE and persist outcome."""
    task = session.get(Task, task_id)
    if task is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Task '{task_id}' not found.")
    pkg_dir = Path(task.package_dir) if task.package_dir else None
    if pkg_dir is None or not (pkg_dir / "repo_base").is_dir():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Task '{task_id}' has no repo_base directory on disk to validate.",
        )

    cfg = get_settings()
    meta_path = pkg_dir / "task.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.is_file() else {}
    langs = meta.get("languages") or json.loads(task.languages_json or '["python"]')
    language = str(langs[0]).lower().strip() if langs else "python"
    if not langs and (pkg_dir / "repo_base" / "package.json").is_file():
        language = "typescript" if (pkg_dir / "repo_base" / "tsconfig.json").is_file() else "javascript"
    from app.sandbox.base import sandbox_image_for_language
    from app.validation.gates import is_js_ts_language

    sbx_cfg = SandboxConfig(
        image=sandbox_image_for_language(language),
        timeout_sec=cfg.sandbox_timeout_sec,
        memory_limit=cfg.sandbox_memory_limit,
        cpu_limit=cfg.sandbox_cpu_limit,
        random_seed=task.seed,
    )
    patch_path = pkg_dir / "reference_solution.patch"
    ctx = TaskContext(
        task_dir=pkg_dir,
        repo_base_dir=pkg_dir / "repo_base",
        patch_bytes=patch_path.read_bytes() if patch_path.exists() else b"",
        hidden_tests=_load_hidden_tests(pkg_dir / "tests"),
        test_command="npx jest" if is_js_ts_language(language) else "pytest",
        flakiness_runs=cfg.flakiness_runs,
        sandbox_config=sbx_cfg,
        language=language,
    )
    gates = [
        BaselineHealthGate(),
        PatchAppliesGate(),
        FailToPassGate(),
        ReferencePassesGate(),
        NoRegressionGate(),
        DeterminismFlakinessGate(),
        IsolationGate(),
    ]
    engine = session.get_bind()

    def _sse(event_type: str, payload: dict[str, Any]) -> str:
        return f"event: {event_type}\ndata: {json.dumps(payload)}\n\n"

    def _generate():
        start_ts = time.monotonic()
        outcomes: list[GateOutcome] = []
        failed_gate: str | None = None

        for idx, gate in enumerate(gates):
            yield _sse("gate_start", {"gate_code": gate.gate_code})
            try:
                outcome = gate.run(runner, ctx)
            except SandboxError as exc:
                outcome = GateOutcome(gate_code=gate.gate_code, passed=False, reason=str(exc))
            outcomes.append(outcome)
            yield _sse("gate_result", outcome.model_dump())

            if not outcome.passed:
                failed_gate = gate.gate_code
                for skipped in gates[idx + 1 :]:
                    sk_out = GateOutcome(
                        gate_code=skipped.gate_code,
                        gate_type=skipped.gate_type,
                        passed=False,
                        reason=f"Skipped after {failed_gate} failure.",
                    )
                    outcomes.append(sk_out)
                    yield _sse("gate_result", sk_out.model_dump())
                break

        passed_all = failed_gate is None
        report_payload = {
            "task_id": task_id,
            "passed": passed_all,
            "failed_gate": failed_gate,
            "duration_sec": round(time.monotonic() - start_ts, 3),
            "flakiness_runs": cfg.flakiness_runs,
            "validated_at": datetime.now(timezone.utc).isoformat(),
            "gates": [g.model_dump() for g in outcomes],
        }
        (pkg_dir / "validation_report.json").write_text(json.dumps(report_payload, indent=2) + "\n", encoding="utf-8")
        (pkg_dir / "run.sh").write_bytes(
            _build_run_sh(task_id, sbx_cfg, cfg.flakiness_runs, language=language).encode("utf-8")
        )

        with Session(engine) as db_sess:
            db_task = db_sess.get(Task, task_id)
            if db_task is not None:
                for row in db_sess.exec(select(GateResult).where(GateResult.task_id == task_id)).all():
                    db_sess.delete(row)
                for g in outcomes:
                    db_sess.add(
                        GateResult(
                            task_id=task_id,
                            gate_code=g.gate_code,
                            gate_type=g.gate_type,
                            passed=g.passed,
                            details_json=json.dumps(g.details),
                            log_excerpt=g.logs[:2000],
                        )
                    )
                db_task.curation_status = "validated" if passed_all else "rejected"
                db_task.rejection_reason = "" if passed_all else f"Re-validation failed at gate {failed_gate}"
                db_sess.add(db_task)
                db_sess.commit()

        yield _sse("done", {"passed": passed_all, "failed_gate": failed_gate, "status": "validated" if passed_all else "rejected"})

    return StreamingResponse(
        _generate(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.patch("/{task_id}", response_model=TaskDetailResponse)
def patch_task_endpoint(
    task_id: str,
    payload: TaskPatchRequest,
    session: Session = Depends(get_session),
) -> TaskDetailResponse:
    """Update task curation status (approve/reject/needs_review) or edit requirements.md."""
    task = session.get(Task, task_id)
    if task is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Task '{task_id}' not found.")

    if payload.curation_status is not None:
        task.curation_status = payload.curation_status
        pkg = Path(task.package_dir) if task.package_dir else None
        if pkg and (pkg / "task.json").is_file():
            meta = json.loads((pkg / "task.json").read_text(encoding="utf-8"))
            meta["status"] = payload.curation_status
            (pkg / "task.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")

    if payload.requirements_md is not None:
        pkg = Path(task.package_dir) if task.package_dir else None
        if pkg and pkg.is_dir():
            (pkg / "requirements.md").write_bytes(payload.requirements_md.replace("\r\n", "\n").encode("utf-8"))

    session.add(task)
    session.commit()
    session.refresh(task)
    return _task_to_detail(session, task)
