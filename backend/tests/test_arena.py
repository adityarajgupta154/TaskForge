"""Tests for Solver Arena: hidden-test isolation, pass@k, pasted diff grading, and leaderboard API."""

import json
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from sqlmodel import Session

from app.config import Settings
from app.db import get_session
from app.llm import FakeLLMClient, LLMClient
from app.main import app
from app.models import Repo, Task
from app.pipeline.agent_schemas import FileEdit, SolverFileEdits
from app.pipeline.analyzer import analyze_repository
from app.pipeline.packager import write_task_package
from app.routers.arena import get_arena_llm_factory
from app.routers.repos import get_sandbox_runner
from app.sandbox.base import BaseSandboxRunner, SandboxConfig, SandboxResult
from app.services.arena import grade_pasted_diff, run_arena_model

_SHOP_API_DIR = Path(__file__).resolve().parent / "fixtures" / "shop-api"
_SECRET_MARKER = "SECRET_HIDDEN_SENTINEL_DO_NOT_LEAK_9911"

_PASS_XML = (
    b'<?xml version="1.0" encoding="utf-8"?>'
    b'<testsuite name="pytest" tests="2" failures="0" errors="0" time="0.1">'
    b'<testcase classname="t" name="test_ac1" time="0.05"/>'
    b'<testcase classname="t" name="test_ac2" time="0.05"/>'
    b'</testsuite>'
)
_FAIL_XML = (
    b'<?xml version="1.0" encoding="utf-8"?>'
    b'<testsuite name="pytest" tests="2" failures="1" errors="0" time="0.1">'
    b'<testcase classname="t" name="test_ac1" time="0.05"><failure message="assert 400 == 200">fail</failure></testcase>'
    b'<testcase classname="t" name="test_ac2" time="0.05"/>'
    b'</testsuite>'
)


class _SpySandboxRunner(BaseSandboxRunner):
    """Records every sandbox invocation and checks solver vs grader separation."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, list[str]]] = []

    def run(
        self,
        workspace_dir: Path,
        command: str,
        *,
        config: SandboxConfig | None = None,
        extra_files: dict[str, bytes] | None = None,
        collect_paths: list[str] | None = None,
    ) -> SandboxResult:
        extra = extra_files or {}
        self.calls.append((command, sorted(extra.keys())))
        if "git apply --check" in command:
            bad = b"BAD_PATCH" in extra.get("reference_solution.patch", b"")
            return SandboxResult(command=command, stdout="ok" if not bad else "", stderr="apply err" if bad else "", exit_code=1 if bad else 0, duration_sec=0.01)

        patch_text = extra.get("reference_solution.patch", b"").decode("utf-8", errors="ignore")
        if "tests_hidden" in command and ("FIRST_ATTEMPT_FAIL" in patch_text or "WRONG_DIFF" in patch_text):
            return SandboxResult(command=command, stdout="1 failed", stderr="", exit_code=1, duration_sec=0.02, collected_files={"/tmp/junit.xml": _FAIL_XML})

        return SandboxResult(command=command, stdout="2 passed", stderr="", exit_code=0, duration_sec=0.02, collected_files={"/tmp/junit.xml": _PASS_XML})


def _seed_arena_tasks(session: Session, tmp_path: Path, count: int = 5) -> tuple[Repo, list[Task]]:
    rmap = analyze_repository(_SHOP_API_DIR, repo_name="shop-api", language="python", framework="fastapi").model_dump_json()
    repo = Repo(
        id="repo-arena-test",
        name="shop-api",
        source_type="sample",
        source_uri="shop-api",
        local_path=str(_SHOP_API_DIR),
        base_commit="base123",
        language="python",
        framework="fastapi",
        test_command="pytest",
        baseline_status="passed",
        baseline_test_count=16,
        repo_map_json=rmap,
    )
    session.add(repo)
    categories = ["parameter_type", "option_command_behavior", "validation_callback", "api_extension", "security_hardening"]
    created: list[Task] = []
    for idx in range(count):
        tid = f"arena-task-{idx + 1}"
        pkg_dir = write_task_package(
            tasks_root=tmp_path,
            task_id=tid,
            repo_id=repo.id,
            repo_dir=_SHOP_API_DIR,
            base_commit="base123",
            title=f"Arena Feature {idx + 1}",
            feature_category=categories[idx % len(categories)],
            difficulty=(idx % 5) + 1,
            estimated_files_touched=1,
            languages=["python"],
            variation_tags={"code_area": "app/config.py"},
            seed=50 + idx,
            generator_model="gpt-4o-mini",
            requirements_md=f"# Arena Feature {idx + 1}\n\n## Acceptance Criteria\n- **AC-1**: Handles valid input.\n",
            patch_text="diff --git a/app/config.py b/app/config.py\n--- a/app/config.py\n+++ b/app/config.py\n@@ -1 +1,2 @@\n+# ref\n",
            test_file_path="tests/test_hidden_secret.py",
            test_code=f"# {_SECRET_MARKER}\ndef test_ac1(client):\n    # assert {_SECRET_MARKER}\n    assert client.get('/health').status_code == 200\n",
            traceability=[{"criterion_id": "AC-1", "test_names": ["test_ac1"]}],
            status="validated",
        )
        (pkg_dir / "visible_tests" / "test_smoke.py").write_text(
            "def test_visible_smoke(client):\n    assert client.get('/health').status_code == 200\n",
            encoding="utf-8",
        )
        t = Task(
            id=tid,
            repo_id=repo.id,
            base_commit="base123",
            title=f"Arena Feature {idx + 1}",
            feature_category=categories[idx % len(categories)],
            difficulty=(idx % 5) + 1,
            curation_status="validated",
            package_dir=str(pkg_dir),
        )
        session.add(t)
        created.append(t)
    session.commit()
    return repo, created


def test_hidden_tests_never_leaked_to_solver_and_pass_at_k(session: Session, tmp_path: Path) -> None:
    """Hidden tests must never appear in solver prompts or solver-phase sandbox extra_files; pass@k aggregates retries."""
    _, tasks = _seed_arena_tasks(session, tmp_path, count=1)
    task = tasks[0]
    captured_prompts: list[str] = []
    attempt_counter = {"n": 0}
    spy_runner = _SpySandboxRunner()

    def _responder(prompt: str) -> str:
        captured_prompts.append(prompt)
        attempt_counter["n"] += 1
        marker = "FIRST_ATTEMPT_FAIL" if attempt_counter["n"] == 1 else "SECOND_ATTEMPT_OK"
        return SolverFileEdits(
            reasoning="Solve task cleanly",
            files=[FileEdit(path="app/config.py", content=f'"""Config."""\nMARKER = "{marker}"\n')],
        ).model_dump_json()

    settings = Settings(_env_file=None, llm_provider="fake", tasks_dir=tmp_path)
    arena_run = run_arena_model(
        session,
        task=task,
        model="gpt-4o",
        k_attempts=2,
        settings=settings,
        runner=spy_runner,
        llm_factory=lambda s, c: LLMClient(FakeLLMClient(responder=_responder, default_cost_usd=0.02), s, c),
    )

    # Hidden test sentinel must NEVER appear in any prompt sent to the solver model
    assert len(captured_prompts) == 2
    for prompt in captured_prompts:
        assert _SECRET_MARKER not in prompt
        assert "test_hidden_secret.py" not in prompt
    assert "test_visible_smoke" in captured_prompts[0]

    # Solver-phase sandbox runs ('tests' without 'tests_hidden') must NEVER receive hidden tests
    solver_sbx_calls = [(cmd, keys) for cmd, keys in spy_runner.calls if "tests_hidden" not in cmd and "git apply --check" not in cmd]
    assert solver_sbx_calls
    for _, extra_keys in solver_sbx_calls:
        assert not any(k.startswith("tests_hidden/") for k in extra_keys)

    # Attempt 1 failed, Attempt 2 passed => pass@1=0.0, pass@2=1.0
    assert arena_run.k_attempts == 2
    assert arena_run.pass_at_1 == 0.0
    assert arena_run.pass_at_k == 1.0
    assert arena_run.passed is True
    assert arena_run.cost_usd == 0.04


def test_pasted_diff_and_multi_model_leaderboard_api(session: Session, tmp_path: Path, monkeypatch) -> None:
    """FR-20 diff grading + Leaderboard API across >=2 models and 5 tasks show category/difficulty spread."""
    _, tasks = _seed_arena_tasks(session, tmp_path, count=5)
    monkeypatch.setattr("app.routers.arena.get_settings", lambda: Settings(_env_file=None, llm_provider="fake", tasks_dir=tmp_path))

    spy_runner = _SpySandboxRunner()

    def _model_factory(sess: Session, cfg: Settings) -> LLMClient:
        class _TwoModelFake(FakeLLMClient):
            def generate(self, prompt: str, *, system_prompt=None, model=None, temperature=0.2, json_schema=None):
                m_name = model or cfg.llm_model
                # Strong model fails only Arena Feature 5; fast model fails Features 2..5
                is_fail = (m_name == "gpt-4o" and "Arena Feature 5" in prompt) or (
                    m_name == "gpt-4o-mini" and "Arena Feature 1" not in prompt
                )
                flag = "WRONG_DIFF" if is_fail else "SOLVED_OK"
                self._responder = lambda _p: SolverFileEdits(
                    reasoning=f"{m_name} {flag}",
                    files=[FileEdit(path="app/config.py", content=f'"""Config."""\nSTATE = "{flag}"\n')],
                ).model_dump_json()
                return super().generate(prompt, system_prompt=system_prompt, model=m_name, temperature=temperature, json_schema=json_schema)

        return LLMClient(_TwoModelFake(default_cost_usd=0.01), sess, cfg)

    app.dependency_overrides[get_session] = lambda: (yield session)
    app.dependency_overrides[get_sandbox_runner] = lambda: spy_runner
    app.dependency_overrides[get_arena_llm_factory] = lambda: _model_factory

    try:
        with TestClient(app) as client:
            for t in tasks:
                for mdl in ("gpt-4o", "gpt-4o-mini"):
                    r = client.post("/arena/run", json={"task_id": t.id, "model": mdl, "k_attempts": 1})
                    assert r.status_code == 201

            # FR-20 pasted diff passing & failing
            ok_diff = client.post(
                "/arena/grade-diff",
                json={
                    "task_id": tasks[0].id,
                    "label": "human-fix",
                    "patch_text": "diff --git a/app/config.py b/app/config.py\n--- a/app/config.py\n+++ b/app/config.py\n@@ -1 +1,2 @@\n+# good\n",
                },
            )
            assert ok_diff.status_code == 201
            assert ok_diff.json()["passed"] is True
            assert ok_diff.json()["mode"] == "pasted_diff"

            bad_diff = client.post(
                "/arena/grade-diff",
                json={"task_id": tasks[0].id, "patch_text": "BAD_PATCH"},
            )
            assert bad_diff.status_code == 201
            assert bad_diff.json()["passed"] is False

            lb_resp = client.get("/arena/leaderboard")
            assert lb_resp.status_code == 200
            lb = lb_resp.json()
            assert lb["total_runs"] == 10
            by_m = {m["model"]: m for m in lb["models"]}
            assert by_m["gpt-4o"]["pass_at_1_pct"] == 80.0
            assert by_m["gpt-4o-mini"]["pass_at_1_pct"] == 20.0
            assert len(lb["by_category"]) >= 5
            assert len(lb["by_difficulty"]) >= 5
    finally:
        app.dependency_overrides.clear()
