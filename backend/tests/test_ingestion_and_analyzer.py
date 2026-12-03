"""Unit and API tests for repo ingestion, language detection, AST analyzer, and /repos."""

import io
import json
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

from app.db import get_session
from app.main import app
from app.pipeline.analyzer import (
    analyze_repository,
    estimate_tokens,
    trim_repo_map_to_budget,
)
from app.pipeline.ingestion import IngestionError, detect_stack
from app.routers.repos import get_sandbox_runner
from app.sandbox.base import BaseSandboxRunner, SandboxConfig, SandboxResult

_SHOP_API_DIR = Path(__file__).resolve().parents[2] / "sample_repos" / "shop-api"

_BASELINE_XML = (
    '<?xml version="1.0" encoding="utf-8"?>'
    '<testsuite name="pytest" tests="16" failures="0" errors="0" time="0.19">'
    + "".join(
        f'<testcase classname="tests.test_shop" name="test_case_{i}" time="0.01" />'
        for i in range(16)
    )
    + "</testsuite>"
).encode("utf-8")

_COVERAGE_JSON = json.dumps(
    {
        "files": {
            "app/services/pricing.py": {"summary": {"percent_covered": 95.5}},
            "app/services/cart_service.py": {"summary": {"percent_covered": 88.0}},
        }
    }
).encode("utf-8")


class _FakeBaselineRunner(BaseSandboxRunner):
    def __init__(self, *, exit_code: int = 0) -> None:
        self.exit_code = exit_code

    def run(
        self,
        workspace_dir: Path,
        command: str,
        *,
        config: SandboxConfig | None = None,
        extra_files: dict[str, bytes] | None = None,
        collect_paths: list[str] | None = None,
    ) -> SandboxResult:
        return SandboxResult(
            command=command,
            stdout="16 passed in 0.19s" if self.exit_code == 0 else "1 failed",
            stderr="",
            exit_code=self.exit_code,
            duration_sec=0.19,
            collected_files={
                "/tmp/junit.xml": _BASELINE_XML,
                "/tmp/coverage.json": _COVERAGE_JSON,
            },
        )


def test_detect_stack_python_and_js(tmp_path: Path) -> None:
    """Auto-detects Python/FastAPI, Python/Flask, and TypeScript/Express."""
    assert detect_stack(_SHOP_API_DIR) == ("python", "fastapi", "pytest")

    flask_dir = tmp_path / "flask-app"
    flask_dir.mkdir()
    (flask_dir / "app.py").write_text("from flask import Flask\n", encoding="utf-8")
    (flask_dir / "requirements.txt").write_text("Flask==3.0.0\n", encoding="utf-8")
    assert detect_stack(flask_dir) == ("python", "flask", "pytest")

    ts_dir = tmp_path / "ts-app"
    ts_dir.mkdir()
    (ts_dir / "tsconfig.json").write_text("{}", encoding="utf-8")
    (ts_dir / "index.ts").write_text("console.log('hi');", encoding="utf-8")
    (ts_dir / "package.json").write_text(
        json.dumps({"dependencies": {"express": "^4.19.0"}, "scripts": {"test": "jest"}}),
        encoding="utf-8",
    )
    assert detect_stack(ts_dir) == ("typescript", "express", "npm test")


def test_python_ast_analyzer_on_shop_api_excludes_known_issues() -> None:
    """PythonASTAnalyzer extracts routes, models, edges, signatures, and hides KNOWN_ISSUES.md."""
    repo_map = analyze_repository(
        _SHOP_API_DIR,
        repo_name="shop-api",
        language="python",
        framework="fastapi",
        coverage_by_file={"app/services/pricing.py": 95.5},
    )

    assert "docs/KNOWN_ISSUES.md" not in repo_map.file_tree
    assert repo_map.total_loc > 900

    route_pairs = {(r.method, r.path) for r in repo_map.routes}
    assert ("GET", "/health") in route_pairs
    assert ("POST", "/cart/{user_id}/items") in route_pairs
    assert ("POST", "/orders/{user_id}/checkout") in route_pairs
    assert ("GET", "/pricing/quote/{user_id}") in route_pairs

    model_names = {m.name for m in repo_map.data_models}
    assert {"Product", "CartItem", "Order", "ShopConfig", "PriceBreakdown"} <= model_names

    edge_pairs = {(e.source, e.target) for e in repo_map.dependency_graph}
    assert ("app.services.order_service", "app.services.pricing") in edge_pairs

    pricing_mod = next(m for m in repo_map.modules if m.module == "app.services.pricing")
    assert pricing_mod.coverage_pct == 95.5
    assert any("def calculate_tax(" in fn.signature for fn in pricing_mod.functions)


def test_js_ts_stub_analyzer_interface(tmp_path: Path) -> None:
    """TreeSitterJSStubAnalyzer fulfills BaseCodeAnalyzer contract for TS repos."""
    ts_dir = tmp_path / "svc"
    ts_dir.mkdir()
    (ts_dir / "server.ts").write_text("export const port = 3000;\n", encoding="utf-8")
    repo_map = analyze_repository(ts_dir, repo_name="svc", language="typescript", framework="express")
    assert repo_map.language == "typescript"
    assert repo_map.total_files == 1
    assert repo_map.modules[0].path == "server.ts"


def test_trim_repo_map_to_budget_preserves_priority_modules() -> None:
    """Token-budget helper fits JSON within max_tokens and keeps priority modules first."""
    repo_map = analyze_repository(_SHOP_API_DIR, repo_name="shop-api", language="python", framework="fastapi")
    full_tokens = estimate_tokens(repo_map.model_dump())
    assert full_tokens > 800

    trimmed, new_tokens, was_trimmed = trim_repo_map_to_budget(
        repo_map,
        max_tokens=800,
        priority_modules=["pricing"],
    )
    assert was_trimmed is True
    assert new_tokens <= 800
    kept_modules = [m["module"] for m in trimmed["modules"]]
    assert any("pricing" in m for m in kept_modules)


def test_repos_api_ingest_list_get_and_map(session: Session) -> None:
    """POST /repos, GET /repos, GET /repos/{id}, GET /repos/{id}/map work end-to-end."""
    app.dependency_overrides[get_session] = lambda: (yield session)
    app.dependency_overrides[get_sandbox_runner] = lambda: _FakeBaselineRunner(exit_code=0)
    try:
        with TestClient(app) as client:
            create_resp = client.post(
                "/repos",
                json={"source_type": "sample", "source_uri": "shop-api"},
            )
            assert create_resp.status_code == 201
            repo = create_resp.json()
            assert repo["name"] == "shop-api"
            assert repo["language"] == "python"
            assert repo["framework"] == "fastapi"
            assert repo["baseline_status"] == "passed"
            assert repo["baseline_test_count"] == 16

            list_resp = client.get("/repos")
            assert list_resp.status_code == 200
            assert len(list_resp.json()) == 1

            detail_resp = client.get(f"/repos/{repo['id']}")
            assert detail_resp.status_code == 200
            assert detail_resp.json()["id"] == repo["id"]

            map_resp = client.get(f"/repos/{repo['id']}/map", params={"max_tokens": 1200, "priority": ["pricing"]})
            assert map_resp.status_code == 200
            map_body = map_resp.json()
            assert map_body["estimated_tokens"] <= 1200
            assert map_body["trimmed"] is True
            assert "docs/KNOWN_ISSUES.md" not in map_body["repo_map"]["file_tree"]
    finally:
        app.dependency_overrides.clear()


def test_repos_api_manual_override_and_zip_upload(session: Session) -> None:
    """Manual stack override and zip upload work while ZipSlip is rejected."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("mini/app.py", "def hello(name: str) -> str:\n    return name\n")
        zf.writestr("mini/requirements.txt", "fastapi==0.115.6\n")
    buf.seek(0)

    app.dependency_overrides[get_session] = lambda: (yield session)
    app.dependency_overrides[get_sandbox_runner] = lambda: _FakeBaselineRunner(exit_code=1)
    try:
        with TestClient(app) as client:
            resp = client.post(
                "/repos/upload",
                files={"file": ("mini.zip", buf.getvalue(), "application/zip")},
                data={"test_command": "pytest -q", "framework": "custom-api"},
            )
            assert resp.status_code == 201
            body = resp.json()
            assert body["framework"] == "custom-api"
            assert body["test_command"] == "pytest -q"
            assert body["baseline_status"] == "failed"
    finally:
        app.dependency_overrides.clear()


def test_zip_traversal_rejected(tmp_path: Path) -> None:
    """Malicious zip containing ../ path traversal raises IngestionError."""
    from app.pipeline.ingestion import _safe_extract_zip

    evil_zip = tmp_path / "evil.zip"
    with zipfile.ZipFile(evil_zip, "w") as zf:
        zf.writestr("../escape.txt", "pwned")

    with pytest.raises(IngestionError, match="Unsafe zip path"):
        _safe_extract_zip(evil_zip, tmp_path / "out")
