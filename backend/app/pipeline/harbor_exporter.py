"""Harbor 0.25.x self-contained task exporter (`instruction.md`, `task.toml`, `solution/`, `tests/`, `environment/`)."""

from __future__ import annotations

import ast
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import tomli_w

from app.pipeline.packager import _rmtree_force


def _write_lf(path: Path, text: str) -> None:
    """Write UTF-8 text with strict Unix LF newlines (required for Linux bash/Docker)."""
    normalized = text.replace("\r\n", "\n")
    if normalized and not normalized.endswith("\n"):
        normalized += "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(normalized.encode("utf-8"))


def extract_fail_to_pass_nodeids(test_file_rel: str, test_code: str) -> list[str]:
    """Extract deterministic pytest nodeids from generated feature test source via AST."""
    file_posix = f"/tests/{Path(test_file_rel).name or 'test_generated_feature.py'}"
    try:
        tree = ast.parse(test_code)
    except SyntaxError:
        return [file_posix]

    nodeids: list[str] = []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test_"):
            nodeids.append(f"{file_posix}::{node.name}")
        elif isinstance(node, ast.ClassDef) and node.name.startswith("Test"):
            for child in node.body:
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)) and child.name.startswith("test_"):
                    nodeids.append(f"{file_posix}::{node.name}::{child.name}")
    return nodeids or [file_posix]


def _difficulty_label(score: int) -> str:
    if score <= 2:
        return "easy"
    if score == 3:
        return "medium"
    return "hard"


def render_environment_dockerfile(*, repo_url: str, base_commit: str, package_name: str = "click") -> str:
    """Render an offline-testable Harbor environment Dockerfile pinned at exact base_commit."""
    _ = package_name
    return "\n".join(
        [
            "FROM python:3.12-slim",
            "",
            "ENV PYTHONDONTWRITEBYTECODE=1 \\",
            "    PYTHONUNBUFFERED=1 \\",
            "    TZ=UTC \\",
            "    PYTHONHASHSEED=42",
            "",
            "RUN apt-get update && apt-get install -y --no-install-recommends \\",
            "    git \\",
            "    patch \\",
            "    && rm -rf /var/lib/apt/lists/*",
            "",
            "RUN pip install --no-cache-dir \\",
            "    pytest==8.3.4 \\",
            "    flit_core==3.12.0",
            "",
            "WORKDIR /app",
            "",
            f"RUN git clone {repo_url} /app \\",
            f"    && git -C /app checkout --detach {base_commit} \\",
            "    && pip install --no-cache-dir --no-deps --no-build-isolation -e .",
            "",
        ]
    )


def render_solve_sh() -> str:
    """Render Harbor solution/solve.sh applying solution/solution.patch inside /app."""
    return "\n".join(
        [
            "#!/bin/bash",
            "set -euo pipefail",
            "",
            'SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"',
            "cd /app",
            'git apply "${SCRIPT_DIR}/solution.patch"',
            "",
        ]
    )


def build_harbor_test_sh(test_filename: str) -> str:
    """Render clean Harbor tests/test.sh without bash/python env hacks."""
    return f"""#!/bin/bash
set +e

mkdir -p /logs/verifier
cd /app

# Run existing regression tests at /app
pytest -q -o cache_dir=/tmp/pytest_p2p_cache --junitxml=/tmp/p2p_junit.xml tests > /logs/verifier/regression.log 2>&1
P2P_EXIT=$?

# Run feature acceptance tests mounted at /tests/
PYTHONPATH="/app/src:${{PYTHONPATH:-}}" pytest -q -o cache_dir=/tmp/pytest_f2p_cache -o filterwarnings=default --junitxml=/tmp/f2p_junit.xml "/tests/{test_filename}" > /logs/verifier/feature.log 2>&1
F2P_EXIT=$?

export TF_P2P_EXIT="$P2P_EXIT"
export TF_F2P_EXIT="$F2P_EXIT"
export TF_TEST_FILENAME="{test_filename}"

python - << 'PYEOF'
import hashlib
import json
import os
import xml.etree.ElementTree as ET
from pathlib import Path

p2p_exit = int(os.environ.get("TF_P2P_EXIT", "1"))
f2p_exit = int(os.environ.get("TF_F2P_EXIT", "1"))
feature_log = Path("/logs/verifier/feature.log").read_text(encoding="utf-8", errors="replace") if Path("/logs/verifier/feature.log").is_file() else ""

def parse_junit(path_str: str) -> dict[str, str]:
    p = Path(path_str)
    if not p.is_file():
        return {{}}
    try:
        root = ET.fromstring(p.read_text(encoding="utf-8", errors="replace"))
    except ET.ParseError:
        return {{}}
    suites = root.findall("testsuite") if root.tag == "testsuites" else [root]
    outcomes: dict[str, str] = {{}}
    for s in suites:
        for tc in s.findall("testcase"):
            cls = tc.attrib.get("classname", "")
            name = tc.attrib.get("name", "")
            if tc.find("error") is not None:
                status = "error"
            elif tc.find("failure") is not None:
                status = "failed"
            elif tc.find("skipped") is not None:
                status = "skipped"
            else:
                status = "passed"
            outcomes[f"{{cls}}::{{name}}" if cls else name] = status
    return outcomes

p2p_outcomes = parse_junit("/tmp/p2p_junit.xml")
f2p_outcomes = parse_junit("/tmp/f2p_junit.xml")

expected_f2p = json.loads(Path("/tests/fail_to_pass.json").read_text(encoding="utf-8"))
expected_f2p_names = [nid.split("::")[-1] for nid in expected_f2p]

p2p_bad = sorted(k for k, v in p2p_outcomes.items() if v in ("failed", "error"))
p2p_outcomes_hash = hashlib.sha256(json.dumps(p2p_outcomes, sort_keys=True).encode("utf-8")).hexdigest()
regression_ok = (p2p_exit == 0) and (len(p2p_bad) == 0) and (len(p2p_outcomes) > 0)

f2p_collection_error = (
    (not f2p_outcomes)
    or any(v == "error" for v in f2p_outcomes.values())
    or any(tok in feature_log for tok in ("ImportError", "ModuleNotFoundError", "SyntaxError", "ERROR collecting"))
)

f2p_by_name = {{k.split("::")[-1]: v for k, v in f2p_outcomes.items()}}
total_f2p = len(expected_f2p_names) if expected_f2p_names else len(f2p_outcomes)
if expected_f2p_names:
    passed_f2p = sum(1 for n in expected_f2p_names if f2p_by_name.get(n) == "passed")
else:
    passed_f2p = sum(1 for v in f2p_outcomes.values() if v == "passed")

if not regression_ok or total_f2p <= 0 or not f2p_outcomes or f2p_collection_error:
    reward = 0.0
elif passed_f2p >= total_f2p and f2p_exit == 0:
    reward = 1.0
else:
    reward = round(passed_f2p / total_f2p, 6)

Path("/logs/verifier/reward.txt").write_text(f"{{reward}}\\n", encoding="utf-8")
Path("/logs/verifier/details.json").write_text(
    json.dumps(
        {{
            "reward": reward,
            "regression_ok": regression_ok,
            "p2p_exit": p2p_exit,
            "p2p_failures": p2p_bad[:20],
            "p2p_count": len(p2p_outcomes),
            "p2p_outcomes_hash": p2p_outcomes_hash,
            "f2p_exit": f2p_exit,
            "f2p_passed": passed_f2p,
            "f2p_total": total_f2p,
            "f2p_outcomes": dict(sorted(f2p_outcomes.items())),
            "f2p_collection_error": f2p_collection_error,
        }},
        indent=2,
    ) + "\\n",
    encoding="utf-8",
)
PYEOF
exit 0
"""


def write_harbor_task_package(
    *,
    out_root: Path,
    task_id: str,
    title: str,
    description: str,
    repo_full_name: str,
    repo_url: str,
    base_commit: str,
    release_tag: str,
    license_name: str,
    feature_category: str,
    difficulty: int,
    target_modules: list[str],
    seed: int,
    generator_model: str,
    instruction_md: str,
    patch_text: str,
    test_file_path: str,
    test_code: str,
    pass_to_pass_ids: list[str],
    novelty_evidence: dict[str, Any] | None = None,
    baseline_test_count: int = 0,
    extra_metadata: dict[str, Any] | None = None,
) -> Path:
    """Write a complete self-contained Harbor 0.25.x task folder under out_root/task_id."""
    task_dir = (out_root / task_id).resolve()
    if task_dir.exists():
        _rmtree_force(task_dir)
    task_dir.mkdir(parents=True, exist_ok=True)

    # 1. instruction.md (ONLY file the evaluated AI sees)
    _write_lf(task_dir / "instruction.md", instruction_md)

    # 2. solution/ (patch + solve.sh)
    sol_dir = task_dir / "solution"
    sol_dir.mkdir(parents=True, exist_ok=True)
    _write_lf(sol_dir / "solution.patch", patch_text)
    _write_lf(sol_dir / "solve.sh", render_solve_sh())

    # 3. tests/ (feature test + fail_to_pass.json + pass_to_pass.json + test.sh)
    tests_dir = task_dir / "tests"
    tests_dir.mkdir(parents=True, exist_ok=True)
    test_filename = Path(test_file_path).name or "test_generated_feature.py"
    _write_lf(tests_dir / test_filename, test_code)
    fail_to_pass = extract_fail_to_pass_nodeids(test_filename, test_code)
    _write_lf(tests_dir / "fail_to_pass.json", json.dumps(fail_to_pass, indent=2))
    _write_lf(tests_dir / "pass_to_pass.json", json.dumps(pass_to_pass_ids, indent=2))
    _write_lf(tests_dir / "test.sh", build_harbor_test_sh(test_filename))

    # 4. environment/Dockerfile
    env_dir = task_dir / "environment"
    env_dir.mkdir(parents=True, exist_ok=True)
    _write_lf(
        env_dir / "Dockerfile",
        render_environment_dockerfile(repo_url=repo_url, base_commit=base_commit),
    )

    # 5. task.toml matching Harbor 0.25.0 TaskConfig schema
    metadata_block: dict[str, Any] = {
        "repository": repo_full_name,
        "repo_url": repo_url,
        "base_commit": base_commit,
        "release_tag": release_tag or "",
        "license": license_name,
        "feature_category": feature_category,
        "difficulty": _difficulty_label(difficulty),
        "difficulty_score": int(difficulty),
        "target_modules": target_modules,
        "seed": int(seed),
        "generator_model": generator_model,
        "baseline_test_count": int(baseline_test_count or len(pass_to_pass_ids)),
        "fail_to_pass_count": len(fail_to_pass),
        "pass_to_pass_count": len(pass_to_pass_ids),
        "novelty_evidence": novelty_evidence or {},
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    if extra_metadata:
        for k, v in extra_metadata.items():
            if v is not None:
                metadata_block[k] = v

    safe_pkg_slug = task_id.lower().replace(" ", "-")
    toml_payload: dict[str, Any] = {
        "schema_version": "1.4",
        "source": repo_url,
        "task": {
            "name": f"taskforge/{safe_pkg_slug}",
            "version": "1.0.0",
            "description": description or title,
            "authors": [{"name": "TaskForge Automated Pipeline", "email": "taskforge@example.com"}],
            "keywords": sorted({"click", "python", feature_category, _difficulty_label(difficulty)}),
        },
        "metadata": metadata_block,
        "verifier": {
            "timeout_sec": 300.0,
        },
        "agent": {
            "timeout_sec": 300.0,
        },
        "environment": {
            "build_timeout_sec": 600.0,
            "workdir": "/app",
            "cpus": 2,
            "memory_mb": 4096,
            "storage_mb": 10240,
            "network_mode": "no-network",
        },
    }
    toml_text = tomli_w.dumps(toml_payload)
    _write_lf(task_dir / "task.toml", toml_text)

    return task_dir
