"""Analytics endpoints: coverage matrix, similarity matrix, and diversity score."""

import json
from collections import Counter
from pathlib import Path
from typing import Any, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlmodel import Session, select

from app.config import get_settings
from app.db import get_session
from app.models import Attempt, GateResult, LLMCall, Repo, Run, Task
from app.variation.dedup import build_similarity_matrix
from app.variation.metrics import compute_diversity_score
from app.variation.planner import CoveragePlanner

router = APIRouter(prefix="/analytics", tags=["analytics"])


def _load_task_artifacts(task: Task) -> tuple[str, str, dict[str, str]]:
    """Read requirements.md, patch, and variation_tags from disk when available."""
    pkg = Path(task.package_dir) if task.package_dir else None
    req = ""
    patch = ""
    tags: dict[str, str] = {}
    if pkg and pkg.is_dir():
        req_file = pkg / "requirements.md"
        patch_file = pkg / "reference_solution.patch"
        meta_file = pkg / "task.json"
        if req_file.is_file():
            req = req_file.read_text(encoding="utf-8")
        if patch_file.is_file():
            patch = patch_file.read_text(encoding="utf-8")
        if meta_file.is_file():
            try:
                tags = json.loads(meta_file.read_text(encoding="utf-8")).get("variation_tags", {})
            except json.JSONDecodeError:
                tags = {}
    return req, patch, tags


def _query_tasks(session: Session, repo_id: Optional[str], status: str | None) -> list[Task]:
    stmt = select(Task)
    if repo_id:
        stmt = stmt.where(Task.repo_id == repo_id)
    if status:
        stmt = stmt.where(Task.curation_status == status)
    return list(session.exec(stmt.order_by(Task.created_at)).all())


@router.get("/coverage")
def get_coverage_matrix(
    repo_id: Optional[str] = Query(default=None),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    """Return category x module x difficulty coverage matrix and heatmap."""
    repo_map: dict[str, Any] = {}
    if repo_id:
        repo = session.get(Repo, repo_id)
        if repo and repo.repo_map_json:
            repo_map = json.loads(repo.repo_map_json)
    else:
        first_repo = session.exec(select(Repo)).first()
        if first_repo and first_repo.repo_map_json:
            repo_map = json.loads(first_repo.repo_map_json)

    planner = CoveragePlanner(repo_map)
    tasks = _query_tasks(session, repo_id, status="validated")
    for task in tasks:
        _, _, tags = _load_task_artifacts(task)
        planner.record_task(
            category=task.feature_category,
            module=tags.get("code_area", ""),
            difficulty=task.difficulty,
        )
    next_plan = planner.pick_next(seed=42)
    payload = planner.to_heatmap_matrix()
    payload["validated_tasks"] = len(tasks)
    payload["recommended_next"] = {
        "category": next_plan.category,
        "target_module": next_plan.target_module,
        "target_difficulty": next_plan.target_difficulty,
    }
    return payload


@router.get("/similarity")
def get_similarity_matrix(
    repo_id: Optional[str] = Query(default=None),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    """Return pairwise similarity matrix across non-rejected tasks."""
    tasks = _query_tasks(session, repo_id, status="validated")
    items: list[tuple[str, str, str, str]] = []
    for task in tasks:
        req, patch, _ = _load_task_artifacts(task)
        items.append((task.id, task.title or task.id, req or task.title, patch))

    sim = build_similarity_matrix(items)
    threshold = get_settings().similarity_threshold
    pairs_above = 0
    mat = sim["matrix"]
    for i in range(len(mat)):
        for j in range(i + 1, len(mat)):
            if mat[i][j] >= threshold:
                pairs_above += 1
    sim["threshold"] = threshold
    sim["pairs_above_threshold"] = pairs_above
    return sim


@router.get("/diversity")
def get_diversity_score(
    repo_id: Optional[str] = Query(default=None),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    """Return composite diversity score and category/difficulty distributions."""
    tasks = _query_tasks(session, repo_id, status="validated")
    items: list[tuple[str, str, str, str]] = []
    task_dicts: list[dict[str, Any]] = []
    for task in tasks:
        req, patch, tags = _load_task_artifacts(task)
        items.append((task.id, task.title or task.id, req or task.title, patch))
        task_dicts.append(
            {
                "id": task.id,
                "feature_category": task.feature_category,
                "difficulty": task.difficulty,
                "variation_tags": tags,
            }
        )
    sim = build_similarity_matrix(items)
    return compute_diversity_score(task_dicts, similarity_matrix=sim["matrix"])


@router.get("/overview")
def get_overview_analytics(session: Session = Depends(get_session)) -> dict[str, Any]:
    """Return overview KPIs, distributions, cost metrics, and recent runs."""
    tasks = session.exec(select(Task)).all()
    runs = session.exec(select(Run).order_by(Run.created_at.desc())).all()
    attempts = session.exec(select(Attempt)).all()
    llm_calls = session.exec(select(LLMCall)).all()

    total = len(tasks)
    validated = [t for t in tasks if t.curation_status == "validated"]
    rejected = [t for t in tasks if t.curation_status == "rejected"]
    mut_vals: list[float] = []
    cov_vals: list[float] = []
    for t in validated:
        m = json.loads(t.metrics_json or "{}")
        if isinstance(m.get("mutation_score"), (int, float)):
            mut_vals.append(float(m["mutation_score"]))
        if isinstance(m.get("coverage"), (int, float)):
            cov_vals.append(float(m["coverage"]))

    repaired_ids = {a.task_id for a in attempts}
    repaired_ok = sum(1 for t in validated if t.id in repaired_ids)
    total_cost = round(sum(c.cost_usd for c in llm_calls), 4)

    return {
        "tasks_generated": total,
        "tasks_validated": len(validated),
        "tasks_rejected": len(rejected),
        "validation_pass_rate": round(100.0 * len(validated) / total, 1) if total else 0.0,
        "repair_success_rate": round(100.0 * repaired_ok / len(repaired_ids), 1) if repaired_ids else 0.0,
        "mean_mutation_score": round(sum(mut_vals) / len(mut_vals), 1) if mut_vals else 0.0,
        "mean_coverage_pct": round(sum(cov_vals) / len(cov_vals), 1) if cov_vals else 0.0,
        "flakiness_rate": 0.0,
        "total_cost_usd": total_cost,
        "cost_per_validated_task": round(total_cost / len(validated), 4) if validated else 0.0,
        "rejection_reasons": dict(Counter(t.rejection_reason or "Gate failure" for t in rejected)),
        "category_distribution": dict(Counter(t.feature_category for t in validated)),
        "difficulty_distribution": dict(Counter(str(t.difficulty) for t in validated)),
        "recent_runs": [
            {
                "id": r.id,
                "repo_id": r.repo_id,
                "seed": r.seed,
                "target_count": r.target_count,
                "status": r.status,
                "total_cost_usd": r.total_cost_usd,
                "created_at": r.created_at.isoformat(),
            }
            for r in runs[:10]
        ],
    }


@router.get("/funnel")
def get_rejection_funnel(
    repo_id: Optional[str] = Query(default=None),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    """Return stage-by-stage hard-gate pass counts for the rejection funnel chart."""
    tasks = _query_tasks(session, repo_id, status=None)
    task_ids = {t.id for t in tasks}
    gate_rows = [g for g in session.exec(select(GateResult)).all() if g.task_id in task_ids]
    gate_order = ["H1", "H8", "H2", "H3", "H4", "H5", "H6", "H7"]
    stages = [{"stage": "generated", "count": len(tasks)}]
    for code in gate_order:
        passed_ids = {g.task_id for g in gate_rows if g.gate_code == code and g.passed}
        stages.append({"stage": code, "count": len(passed_ids)})
    stages.append({"stage": "validated", "count": sum(1 for t in tasks if t.curation_status == "validated")})
    return {"stages": stages}


def compute_per_repo_breakdown(session: Session) -> list[dict[str, Any]]:
    """Compute per-repository validation pass rate, mutation score, coverage, and diversity."""
    repos = session.exec(select(Repo).order_by(Repo.created_at)).all()
    all_tasks = session.exec(select(Task).order_by(Task.created_at)).all()
    tasks_by_repo: dict[str, list[Task]] = {}
    for task in all_tasks:
        tasks_by_repo.setdefault(task.repo_id, []).append(task)

    # Also include any orphan repo_ids referenced only in Task rows
    seen_repo_ids = {r.id for r in repos}
    rows: list[dict[str, Any]] = []

    def _summarize(repo_obj: Repo | None, repo_id: str, r_tasks: list[Task]) -> dict[str, Any]:
        validated = [t for t in r_tasks if t.curation_status == "validated"]
        rejected = [t for t in r_tasks if t.curation_status == "rejected"]
        mut_vals: list[float] = []
        cov_vals: list[float] = []
        q_vals: list[float] = []
        sim_items: list[tuple[str, str, str, str]] = []
        div_tasks: list[dict[str, Any]] = []

        for t in validated:
            m = json.loads(t.metrics_json or "{}")
            if isinstance(m.get("mutation_score"), (int, float)):
                mut_vals.append(float(m["mutation_score"]))
            if isinstance(m.get("coverage"), (int, float)):
                cov_vals.append(float(m["coverage"]))
            if t.quality_score:
                q_vals.append(float(t.quality_score))
            req, patch, tags = _load_task_artifacts(t)
            sim_items.append((t.id, t.title or t.id, req or t.title, patch))
            div_tasks.append(
                {
                    "id": t.id,
                    "feature_category": t.feature_category,
                    "difficulty": t.difficulty,
                    "variation_tags": tags,
                }
            )

        if validated:
            sim_mat = build_similarity_matrix(sim_items)
            div = compute_diversity_score(div_tasks, similarity_matrix=sim_mat["matrix"])
        else:
            div = {"diversity_score": 0.0, "unique_categories": 0, "unique_difficulties": 0}

        lang = (
            repo_obj.language
            if repo_obj is not None
            else (json.loads(r_tasks[0].languages_json or '["python"]')[0] if r_tasks else "python")
        )
        return {
            "repo_id": repo_id,
            "repo_name": repo_obj.name if repo_obj is not None else repo_id,
            "language": lang,
            "framework": repo_obj.framework if repo_obj is not None else "unknown",
            "baseline_status": repo_obj.baseline_status if repo_obj is not None else "unknown",
            "baseline_test_count": repo_obj.baseline_test_count if repo_obj is not None else 0,
            "loc_count": repo_obj.loc_count if repo_obj is not None else 0,
            "tasks_generated": len(r_tasks),
            "tasks_validated": len(validated),
            "tasks_rejected": len(rejected),
            "validation_pass_rate": round(100.0 * len(validated) / len(r_tasks), 1) if r_tasks else 0.0,
            "mean_mutation_score": round(sum(mut_vals) / len(mut_vals), 1) if mut_vals else 0.0,
            "mean_coverage_pct": round(sum(cov_vals) / len(cov_vals), 1) if cov_vals else 0.0,
            "mean_quality_score": round(sum(q_vals) / len(q_vals), 1) if q_vals else 0.0,
            "diversity_score": float(div["diversity_score"]),
            "unique_categories": int(div["unique_categories"]),
            "unique_difficulties": int(div["unique_difficulties"]),
        }

    for r in repos:
        rows.append(_summarize(r, r.id, tasks_by_repo.get(r.id, [])))
    for rid, r_tasks in tasks_by_repo.items():
        if rid not in seen_repo_ids:
            rows.append(_summarize(None, rid, r_tasks))
    return rows


@router.get("/per-repo")
def get_per_repo_analytics(session: Session = Depends(get_session)) -> dict[str, Any]:
    """Return per-repository validation pass rate, mutation score, coverage, and diversity."""
    return {"repos": compute_per_repo_breakdown(session)}


class RepeatabilityRequest(BaseModel):
    run_a_id: str
    run_b_id: str


@router.post("/repeatability")
def compare_runs_repeatability(
    payload: RepeatabilityRequest,
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    """Compare two generation runs to verify same-seed spec & gate repeatability."""
    tasks_a = session.exec(select(Task).where(Task.run_id == payload.run_a_id).order_by(Task.seed)).all()
    tasks_b = session.exec(select(Task).where(Task.run_id == payload.run_b_id).order_by(Task.seed)).all()
    pairs = []
    all_match = bool(tasks_a) and len(tasks_a) == len(tasks_b)
    for ta, tb in zip(tasks_a, tasks_b):
        req_a = (Path(ta.package_dir) / "requirements.md").read_text(encoding="utf-8") if ta.package_dir and (Path(ta.package_dir) / "requirements.md").is_file() else ta.title
        req_b = (Path(tb.package_dir) / "requirements.md").read_text(encoding="utf-8") if tb.package_dir and (Path(tb.package_dir) / "requirements.md").is_file() else tb.title
        spec_match = req_a == req_b
        status_match = ta.curation_status == tb.curation_status
        all_match = all_match and spec_match and status_match
        pairs.append(
            {
                "task_a_id": ta.id,
                "task_b_id": tb.id,
                "seed_a": ta.seed,
                "seed_b": tb.seed,
                "identical_spec": spec_match,
                "identical_status": status_match,
            }
        )
    return {"run_a_id": payload.run_a_id, "run_b_id": payload.run_b_id, "identical": all_match, "comparisons": pairs}
