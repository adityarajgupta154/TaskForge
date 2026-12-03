"""Task package writer producing PRD Section 4 folders and task.json."""

import json
import os
import shutil
import stat
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _rmtree_force(target: Path) -> None:
    """Remove directory tree reliably on Windows even with read-only git/AV handles."""
    def _on_error(func, p, _exc_info):
        try:
            os.chmod(p, stat.S_IWRITE)
            func(p)
        except OSError:
            pass

    for attempt in range(4):
        if not target.exists():
            return
        try:
            shutil.rmtree(target, onerror=_on_error)
            return
        except PermissionError:
            if attempt == 3:
                raise
            time.sleep(0.05 * (attempt + 1))


def write_task_package(
    *,
    tasks_root: Path,
    task_id: str,
    repo_id: str,
    repo_dir: Path,
    base_commit: str,
    title: str,
    feature_category: str,
    difficulty: int,
    estimated_files_touched: int,
    languages: list[str],
    variation_tags: dict[str, str],
    seed: int,
    generator_model: str,
    requirements_md: str,
    patch_text: str,
    test_file_path: str,
    test_code: str,
    traceability: list[dict[str, Any]],
    gates: dict[str, bool] | None = None,
    metrics: dict[str, Any] | None = None,
    status: str = "draft",
) -> Path:
    """Materialize tasks/<task_id>/ folder structure matching PRD Section 4."""
    task_dir = tasks_root / task_id
    task_dir.mkdir(parents=True, exist_ok=True)

    repo_base_dst = task_dir / "repo_base"
    if repo_base_dst.exists():
        _rmtree_force(repo_base_dst)
    shutil.copytree(
        repo_dir,
        repo_base_dst,
        ignore=shutil.ignore_patterns(".git", ".venv", "__pycache__", ".pytest_cache", "node_modules", "dist", "coverage"),
    )
    known_issues = repo_base_dst / "docs" / "KNOWN_ISSUES.md"
    if known_issues.exists():
        known_issues.unlink()

    (task_dir / "requirements.md").write_bytes(requirements_md.replace("\r\n", "\n").encode("utf-8"))
    (task_dir / "reference_solution.patch").write_bytes(patch_text.replace("\r\n", "\n").encode("utf-8"))

    tests_dir = task_dir / "tests"
    if tests_dir.exists():
        _rmtree_force(tests_dir)
    tests_dir.mkdir(parents=True, exist_ok=True)
    test_filename = Path(test_file_path).name or "test_generated_feature.py"
    (tests_dir / test_filename).write_bytes(test_code.replace("\r\n", "\n").encode("utf-8"))

    (task_dir / "visible_tests").mkdir(parents=True, exist_ok=True)
    (task_dir / "traceability.json").write_text(json.dumps(traceability, indent=2) + "\n", encoding="utf-8")

    task_meta = {
        "task_id": task_id,
        "repo_id": repo_id,
        "base_commit": base_commit,
        "title": title,
        "feature_category": feature_category,
        "difficulty": difficulty,
        "estimated_files_touched": max(1, estimated_files_touched),
        "languages": languages,
        "variation_tags": variation_tags,
        "seed": seed,
        "generator_model": generator_model,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "gates": gates or {},
        "metrics": metrics or {},
        "status": status,
    }
    (task_dir / "task.json").write_text(json.dumps(task_meta, indent=2) + "\n", encoding="utf-8")
    return task_dir
