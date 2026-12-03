"""Comprehensive API tests covering runs/SSE, tasks, analytics, exports, demo, settings, and errors."""

import io
import json
import time
import zipfile
from pathlib import Path

from fastapi.testclient import TestClient
from sqlmodel import Session

from app.config import Settings
from app.db import get_session
from app.llm import FakeLLMClient, LLMClient
from app.main import app
from app.pipeline.agent_schemas import (
    AcceptanceCriterion,
    FeatureIdea,
    FileEdit,
    GeneratedTestSuite,
    PinnedInterface,
    SolverFileEdits,
    TaskSpec,
    TraceabilityEntry,
)
from app.routers.repos import get_sandbox_runner
from app.routers.runs import get_llm_factory, get_sandbox_factory
from app.sandbox.base import BaseSandboxRunner, SandboxConfig, SandboxResult
from scripts.repeatability_experiment import _OfflineExperimentSandbox, _make_offline_responder


def _seed_fake_llm_factory():
    def _factory(sess: Session, cfg: Settings) -> LLMClient:
        return LLMClient(FakeLLMClient(responder=_make_offline_responder()), sess, cfg)

    return _factory


def test_runs_create_stream_sse_cancel_and_resume(session: Session, tmp_path: Path, monkeypatch) -> None:
    """POST /runs launches background worker, streams SSE events, and supports cancel/resume."""
    monkeypatch.setattr("app.config.get_settings", lambda: Settings(_env_file=None, llm_provider="fake", flakiness_runs=2, tasks_dir=tmp_path))
    app.dependency_overrides[get_session] = lambda: (yield session)
    app.dependency_overrides[get_sandbox_runner] = lambda: _OfflineExperimentSandbox()
    app.dependency_overrides[get_sandbox_factory] = lambda: (lambda: _OfflineExperimentSandbox())
    app.dependency_overrides[get_llm_factory] = _seed_fake_llm_factory

    try:
        with TestClient(app) as client:
            repo = client.post("/repos", json={"source_type": "sample", "source_uri": "shop-api"}).json()
            run_resp = client.post(
                "/runs",
                json={"repo_id": repo["id"], "count": 2, "seed": 42, "concurrency": 2, "planner_mode": "coverage"},
            )
            assert run_resp.status_code == 201
            run_id = run_resp.json()["id"]

            # Watch SSE stream until done
            sse_lines: list[str] = []
            with client.stream("GET", f"/runs/{run_id}/events") as stream:
                assert stream.status_code == 200
                for line in stream.iter_lines():
                    if line:
                        sse_lines.append(line)
                    if '"event_type": "done"' in line:
                        break
            assert any("stage_change" in l or "gate_result" in l for l in sse_lines)
            assert any('"event_type": "done"' in l for l in sse_lines)

            # Verify run completed and tasks exist
            for _ in range(20):
                cur = client.get(f"/runs/{run_id}").json()
                if cur["status"] == "completed":
                    break
                time.sleep(0.05)
            assert cur["status"] == "completed"
            assert cur["counters"]["validated"] == 2

            # Cancel & Resume check on a new run
            r2 = client.post("/runs", json={"repo_id": repo["id"], "count": 1, "seed": 88}).json()
            c_resp = client.post(f"/runs/{r2['id']}/cancel")
            assert c_resp.status_code == 200
            res_resp = client.post(f"/runs/{r2['id']}/resume")
            assert res_resp.status_code == 200
    finally:
        app.dependency_overrides.clear()


def test_demo_load_tasks_analytics_and_exports(session: Session, tmp_path: Path, monkeypatch) -> None:
    """Demo load, task filters/revalidate/patch, analytics, JSONL, ZIP, and 10-section Evidence Pack work."""
    monkeypatch.setattr("app.services.demo_loader.get_settings", lambda: Settings(_env_file=None, tasks_dir=tmp_path))
    monkeypatch.setattr("app.routers.tasks.get_settings", lambda: Settings(_env_file=None, flakiness_runs=2, tasks_dir=tmp_path))

    app.dependency_overrides[get_session] = lambda: (yield session)
    app.dependency_overrides[get_sandbox_runner] = lambda: _OfflineExperimentSandbox()
    try:
        with TestClient(app) as client:
            demo_resp = client.post("/demo/load")
            assert demo_resp.status_code == 200
            assert demo_resp.json()["total_demo_tasks"] == 21

            # Filter & search tasks
            all_tasks = client.get("/tasks").json()
            assert len(all_tasks) == 21
            assert all(t["is_demo"] is True for t in all_tasks)

            filtered = client.get("/tasks", params={"category": "validation_callback", "q": "rounding"}).json()
            assert len(filtered) == 1
            tid = filtered[0]["id"]

            # Detail + Patch status + Revalidate
            detail = client.get(f"/tasks/{tid}").json()
            assert detail["requirements_md"]
            assert detail["reference_patch"]

            patched = client.patch(f"/tasks/{tid}", json={"curation_status": "published"})
            assert patched.status_code == 200
            assert patched.json()["curation_status"] == "published"

            reval = client.post(f"/tasks/{tid}/revalidate")
            assert reval.status_code == 200
            assert reval.json()["curation_status"] == "validated"

            # Streamed SSE re-validation
            stream_lines: list[str] = []
            with client.stream("GET", f"/tasks/{tid}/revalidate/stream") as stream:
                assert stream.status_code == 200
                for line in stream.iter_lines():
                    if line:
                        stream_lines.append(line)
            assert any("event: gate_result" in l for l in stream_lines)
            assert any("event: done" in l for l in stream_lines)

            # Analytics overview & funnel
            ov = client.get("/analytics/overview").json()
            assert ov["tasks_generated"] == 21
            assert ov["tasks_validated"] == 20

            funnel = client.get("/analytics/funnel").json()
            assert funnel["stages"][0]["stage"] == "generated"
            assert funnel["stages"][0]["count"] == 21

            # Exports: single ZIP, batch ZIP, JSONL, Evidence Pack
            z1 = client.get(f"/exports/tasks/{tid}/zip")
            assert z1.status_code == 200
            with zipfile.ZipFile(io.BytesIO(z1.content)) as zf:
                assert f"{tid}/task.json" in zf.namelist()

            z_batch = client.post("/exports/batch/zip", json={"status": "validated"})
            assert z_batch.status_code == 200

            jsonl = client.get("/exports/jsonl", params={"status": "validated"})
            assert jsonl.status_code == 200
            rows = [json.loads(line) for line in jsonl.text.strip().splitlines()]
            assert len(rows) == 20
            assert {"instance_id", "problem_statement", "patch", "test_patch"} <= set(rows[0].keys())

            ev = client.get("/exports/evidence-pack")
            assert ev.status_code == 200
            for sec in ("## 1.", "## 2.", "## 3.", "## 4.", "## 5.", "## 6.", "## 7.", "## 8.", "## 9.", "## 10."):
                assert sec in ev.text
    finally:
        app.dependency_overrides.clear()


def test_settings_masked_key_and_error_envelope(session: Session) -> None:
    """GET/PUT /settings masks API keys and errors use the unified envelope."""
    from app.config import get_settings

    app.dependency_overrides[get_session] = lambda: (yield session)
    try:
        with TestClient(app) as client:
            upd = client.put("/settings", json={"llm_api_key": "sk-secret12345678", "mutation_target_pct": 75.0})
            assert upd.status_code == 200
            body = upd.json()
            assert body["llm_api_key_masked"] == "sk-****5678"
            assert "sk-secret12345678" not in json.dumps(body)
            assert body["mutation_target_pct"] == 75.0

            not_found = client.get("/tasks/does-not-exist")
            assert not_found.status_code == 404
            err = not_found.json()
            assert err["error"]["code"] == "http_404"
            assert "not found" in err["error"]["message"].lower()

            bad_req = client.post("/runs", json={"repo_id": "x", "count": 999})
            assert bad_req.status_code == 422
            assert bad_req.json()["error"]["code"] == "validation_error"
    finally:
        app.dependency_overrides.clear()
        get_settings.cache_clear()
