"""Precomputed demo data loader creating 21 realistic labeled tasks across 3 repos & 2 languages."""

import json
from pathlib import Path
from sqlmodel import Session, select

from app.config import get_settings
from app.models import Attempt, GateResult, LLMCall, Repo, Run, Task
from app.pipeline.analyzer import analyze_repository
from app.pipeline.packager import write_task_package
from app.pipeline.taxonomy import FEATURE_TAXONOMY

_DEMO_SPECS: list[tuple[str, str, str, int, str, str, float, float]] = [
    ("demo-shop-01", "shop-api", "Add promotional discount code application and checkout persistence", "new_feature", 3, "app/services/pricing.py", 88.0, 94.0),
    ("demo-shop-02", "shop-api", "Add currency rounding precision configuration to pricing helper", "validation_callback", 2, "app/services/pricing.py", 92.0, 96.0),
    ("demo-shop-03", "shop-api", "Reject negative and zero cart quantities and negative product prices", "validation_error_handling", 2, "app/services/cart_service.py", 85.0, 95.0),
    ("demo-shop-04", "shop-api", "Make multi-item checkout stock decrement atomic on insufficient inventory", "concurrency_idempotency", 4, "app/services/order_service.py", 80.0, 91.0),
    ("demo-shop-05", "shop-api", "Introduce tiered free-shipping thresholds by user tier and order weight", "business_rule_change", 3, "app/services/pricing.py", 78.0, 92.0),
    ("demo-shop-06", "shop-api", "Add cursor pagination and price-range filtering to GET /products", "api_extension", 3, "app/routers/products.py", 84.0, 93.0),
    ("demo-shop-07", "shop-api", "Support soft-delete and archive restoration for catalog products", "data_persistence", 3, "app/services/product_service.py", 76.0, 90.0),
    ("demo-shop-08", "shop-api", "Extract Strategy pattern for shipping fee calculators without API changes", "refactor_behavior_preserved", 4, "app/services/pricing.py", 82.0, 94.0),
    ("demo-shop-09", "shop-api", "Add TTL cache on catalog filter queries invalidated on product writes", "performance", 4, "app/services/product_service.py", 79.0, 91.0),
    ("demo-shop-10", "shop-api", "Enforce per-user sliding-window rate limiting on checkout endpoint", "security", 5, "app/routers/orders.py", 86.0, 92.0),
    ("demo-shop-11", "shop-api", "Add pluggable order-confirmation webhook dispatcher with deterministic fake", "integration", 4, "app/services/order_service.py", 81.0, 90.0),
    ("demo-shop-12", "shop-api", "Add product wishlist endpoints per user with duplicate guard", "new_feature", 1, "app/routers/users.py", 90.0, 97.0),
    ("demo-task-13", "taskboard", "Support recurring task due-date schedules on project boards", "new_feature", 3, "app/services/task_service.py", 83.0, 92.0),
    ("demo-task-14", "taskboard", "Validate cyclic dependency rejection when linking subtasks", "validation_error_handling", 4, "app/services/task_service.py", 87.0, 95.0),
    ("demo-task-15", "taskboard", "Add bulk status transition endpoint with partial-error summary", "api_extension", 2, "app/routers/tasks.py", 77.0, 91.0),
    ("demo-task-16", "taskboard", "Add strict inclusive/exclusive due-date comparison option on filters", "option_command_behavior", 2, "app/services/task_service.py", 89.0, 94.0),
    ("demo-inv-17", "inventory-service", "Reject same-warehouse transfers and enforce positive integer deltas", "validation_error_handling", 2, "src/services/inventoryService.ts", 86.0, 93.0),
    ("demo-inv-18", "inventory-service", "Add reservation expiration TTL and automatic expired-hold release", "new_feature", 4, "src/services/inventoryService.ts", 84.0, 91.0),
    ("demo-inv-19", "inventory-service", "Support exact integer-cents formatting mode in valuation summaries", "help_formatting", 3, "src/services/inventoryService.ts", 91.0, 95.0),
    ("demo-inv-20", "inventory-service", "Add paginated SKU stock-movement ledger endpoint GET /transfers", "api_extension", 3, "src/routes/items.ts", 80.0, 92.0),
    ("demo-task-21", "taskboard", "Rejected draft: ambiguous webhook retry backoff without status codes", "integration", 5, "app/services/hooks.py", 45.0, 62.0),
]


def load_demo_data(session: Session, *, tasks_root: Path | None = None) -> dict[str, int]:
    """Idempotently load precomputed labeled demo tasks across all 3 sample repos."""
    settings = get_settings()
    out_root = tasks_root or settings.tasks_dir
    out_root.mkdir(parents=True, exist_ok=True)
    sample_root = Path(__file__).resolve().parents[2] / "tests" / "fixtures"

    repo_defs = [
        ("shop-api", "repo-demo-shop", "python", "fastapi", "pytest", 16),
        ("taskboard", "repo-demo-board", "python", "fastapi", "pytest", 11),
        ("inventory-service", "repo-demo-inventory", "typescript", "express", "npm test", 10),
    ]

    # Ensure demo repos exist
    repo_ids: dict[str, str] = {}
    repo_dirs: dict[str, Path] = {}
    repo_langs: dict[str, str] = {}
    for repo_name, id_val, lang, fw, test_cmd, base_tests in repo_defs:
        r_dir = sample_root / repo_name
        repo_dirs[repo_name] = r_dir
        repo_langs[repo_name] = lang
        existing = session.get(Repo, id_val)
        if existing is None:
            if r_dir.is_dir():
                rmap_obj = analyze_repository(r_dir, repo_name=repo_name, language=lang, framework=fw)
                rmap = rmap_obj.model_dump_json()
                loc_cnt = rmap_obj.total_loc
                local_path = str(r_dir)
            else:
                rmap = json.dumps({"repo_name": repo_name, "language": lang, "framework": fw, "modules": []})
                loc_cnt = 900
                local_path = str(out_root)
            existing = Repo(
                id=id_val,
                name=repo_name,
                source_type="sample",
                source_uri=repo_name,
                local_path=local_path,
                base_commit="demo-base",
                language=lang,
                framework=fw,
                test_command=test_cmd,
                baseline_status="passed",
                baseline_test_count=base_tests,
                repo_map_json=rmap,
                loc_count=loc_cnt,
            )
            session.add(existing)
        repo_ids[repo_name] = id_val

    demo_run_id = "run-demo-precomputed"
    if session.get(Run, demo_run_id) is None:
        session.add(
            Run(
                id=demo_run_id,
                repo_id=repo_ids["shop-api"],
                seed=42,
                target_count=len(_DEMO_SPECS),
                categories_json=json.dumps([c.id for c in FEATURE_TAXONOMY]),
                status="completed",
                total_cost_usd=round(0.03 * len(_DEMO_SPECS), 2),
                total_tokens=24500,
            )
        )
    session.commit()

    inserted = 0
    for idx, (tid, repo_name, title, cat, diff, code_area, mut_score, cov_pct) in enumerate(_DEMO_SPECS):
        if session.get(Task, tid) is not None:
            continue
        is_rejected = idx == len(_DEMO_SPECS) - 1
        lang = repo_langs[repo_name]
        r_dir = repo_dirs[repo_name] if repo_dirs[repo_name].is_dir() else repo_dirs["shop-api"]
        status = "rejected" if is_rejected else "validated"
        ws_rej = 1 if is_rejected else 3
        q_score = 48.0 if is_rejected else round(min(98.5, 65.0 + (mut_score - 70.0) * 0.6 + (cov_pct - 85.0) * 0.8), 1)
        req_md = (
            f"# [DEMO PRE-GENERATED] {title}\n\n"
            f"## User Story\nAs a developer evaluating TaskForge, I need {title.lower()}.\n\n"
            f"## Acceptance Criteria\n- **AC-1**: Given valid state in `{code_area}`, when invoked, then expected behavior holds.\n"
        )
        comment_prefix = "//" if lang == "typescript" else "#"
        patch_txt = (
            f"diff --git a/{code_area} b/{code_area}\n"
            f"--- a/{code_area}\n+++ b/{code_area}\n@@ -1 +1,2 @@\n+{comment_prefix} demo implementation for {tid}\n"
        )
        if lang == "typescript":
            t_file = f"tests/{tid.replace('-', '_')}.test.ts"
            t_name = f"{tid} handles /health"
            test_code = f'import request from "supertest";\nimport {{ app }} from "../src/app";\ntest("{t_name}", async () => {{ const res = await request(app).get("/health"); expect(res.status).toBe(200); }});\n'
        else:
            t_file = f"tests/test_{tid.replace('-', '_')}.py"
            t_name = f"test_{tid.replace('-', '_')}"
            test_code = f"def {t_name}(client):\n    assert client.get('/health').status_code == 200\n"

        metrics = {
            "mutation_score": mut_score,
            "coverage": cov_pct,
            "flakiness_rate": 0.0,
            "wrong_solutions_rejected": ws_rej,
            "wrong_solutions_total": 3,
            "pass_at_k": 0.5 if diff >= 4 else 1.0,
            "clarity": "ambiguous_spec" if is_rejected else "clear",
            "quality_score": q_score,
            "similarity_score": round(0.12 + (idx % 5) * 0.07, 2),
        }
        hard_gates = {g: (False if (is_rejected and g == "H3") else True) for g in ("H1", "H2", "H3", "H4", "H5", "H6", "H7", "H8")}

        pkg_dir = out_root / tid
        if r_dir.is_dir():
            pkg_dir = write_task_package(
                tasks_root=out_root,
                task_id=tid,
                repo_id=repo_ids[repo_name],
                repo_dir=r_dir,
                base_commit="demo-base",
                title=f"[DEMO] {title}",
                feature_category=cat,
                difficulty=diff,
                estimated_files_touched=max(1, diff - 1),
                languages=[lang],
                variation_tags={"code_area": code_area, "requirement_style": "user_story", "test_style": "api"},
                seed=100 + idx,
                generator_model="precomputed-demo",
                requirements_md=req_md,
                patch_text=patch_txt,
                test_file_path=t_file,
                test_code=test_code,
                traceability=[{"criterion_id": "AC-1", "test_names": [t_name]}],
                gates=hard_gates,
                metrics=metrics,
                status=status,
            )
            (pkg_dir / "validation_report.json").write_text(
                json.dumps(
                    {
                        "task_id": tid,
                        "is_demo": True,
                        "passed": not is_rejected,
                        "quality_score": q_score,
                        "decision": status,
                        "metrics": metrics,
                        "gates": [{"gate_code": k, "gate_type": "hard", "passed": v, "reason": "Precomputed demo gate"} for k, v in hard_gates.items()],
                    },
                    indent=2,
                ),
                encoding="utf-8",
            )

        task = Task(
            id=tid,
            run_id=demo_run_id,
            repo_id=repo_ids[repo_name],
            base_commit="demo-base",
            title=f"[DEMO] {title}",
            feature_category=cat,
            difficulty=diff,
            estimated_files_touched=max(1, diff - 1),
            languages_json=json.dumps([lang]),
            seed=100 + idx,
            generator_model="precomputed-demo",
            pipeline_stage="completed" if not is_rejected else "failed",
            pipeline_state="completed" if not is_rejected else "failed",
            curation_status=status,
            rejection_reason="S3 ambiguous_spec & H3 failed after 2 retries" if is_rejected else "",
            metrics_json=json.dumps(metrics),
            quality_score=q_score,
            similarity_max=float(metrics["similarity_score"]),
            is_demo=True,
            package_dir=str(pkg_dir),
            duration_sec=18.5 + idx * 1.4,
        )
        session.add(task)
        for code, passed in hard_gates.items():
            session.add(GateResult(task_id=tid, gate_code=code, gate_type="hard", passed=passed))
        session.add(GateResult(task_id=tid, gate_code="S1", gate_type="soft", passed=mut_score >= 70.0, score=mut_score))
        session.add(GateResult(task_id=tid, gate_code="S2", gate_type="soft", passed=cov_pct >= 90.0, score=cov_pct))
        if idx in (3, 7, 15):
            session.add(Attempt(task_id=tid, attempt_number=0, failed_stage="H3", repair_target="solver", error_summary="Initial test assertion mismatch repaired on retry 1"))
        session.add(LLMCall(run_id=demo_run_id, task_id=tid, stage="demo", provider="precomputed", model="precomputed-demo", prompt_hash=f"demo-{tid}", input_tokens=900, output_tokens=600, cost_usd=0.03))
        inserted += 1

    session.commit()
    return {"loaded": inserted, "total_demo_tasks": len(_DEMO_SPECS)}
