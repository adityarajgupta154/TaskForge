"""Unit and integration tests for Phase C Harbor validation, determinism, solver signal, repeatability, and evidence."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
from sqlmodel import Session

from app.config import Settings
from app.db import build_engine, init_db
from app.llm import FakeLLMClient, LLMClient
from app.models import Attempt, Repo
from app.pipeline.analyzer import analyze_repository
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
from app.pipeline.evidence_harbor import run_harbor_repeatability_experiment, validate_harbor_output_dir
from app.pipeline.harbor_exporter import write_harbor_task_package
from app.pipeline.orchestrator import PipelineOrchestrator
from app.sandbox.base import BaseSandboxRunner, SandboxConfig, SandboxResult
from app.sandbox.local_runner import LocalIsolatedSandboxRunner
from app.validation.harbor_runner import build_harbor_run_command, validate_harbor_task
from app.validation.quality_gates import ClarityDiagnosis, WrongImplementation, WrongSolutionsBatch
from taskforge.cli import main as cli_main
from tests.test_harbor_pipeline import _init_mini_click_git_repo


def _write_fake_harbor_job(
    job_dir: Path,
    *,
    repeats: int,
    rewards: list[float | None],
    regression_ok: bool = True,
    f2p_passed: int = 0,
    f2p_total: int = 2,
    f2p_collection_error: bool = False,
    per_attempt_f2p: list[dict[str, str]] | None = None,
) -> None:
    job_dir.mkdir(parents=True, exist_ok=True)
    for i in range(repeats):
        tdir = job_dir / f"trial-{i + 1}"
        (tdir / "verifier").mkdir(parents=True, exist_ok=True)
        r = rewards[i] if i < len(rewards) else rewards[-1]
        if r is None:
            (tdir / "exception.txt").write_text("Container crashed during verifier setup.\n", encoding="utf-8")
            continue
        (tdir / "verifier" / "reward.txt").write_text(f"{r}\n", encoding="utf-8")
        outcomes = (
            per_attempt_f2p[i]
            if per_attempt_f2p and i < len(per_attempt_f2p)
            else {"test_a": "passed" if r == 1.0 else "failed", "test_b": "passed" if r == 1.0 else "failed"}
        )
        (tdir / "verifier" / "details.json").write_text(
            json.dumps(
                {
                    "reward": r,
                    "regression_ok": regression_ok,
                    "p2p_count": 10,
                    "p2p_failures": [] if regression_ok else ["tests/test_basic.py::test_fail"],
                    "p2p_outcomes_hash": "abc123",
                    "f2p_passed": f2p_passed,
                    "f2p_total": f2p_total,
                    "f2p_outcomes": outcomes,
                    "f2p_collection_error": f2p_collection_error,
                }
            ),
            encoding="utf-8",
        )
        (tdir / "verifier" / "feature.log").write_text("mock feature log\n", encoding="utf-8")
        (tdir / "verifier" / "regression.log").write_text("mock regression log\n", encoding="utf-8")


def _parse_flag(cmd: list[str], flag: str) -> str:
    idx = cmd.index(flag)
    return cmd[idx + 1]


def test_harbor_runner_nop_oracle_determinism_and_raw_logs(tmp_path: Path) -> None:
    """Automated Harbor runner verifies nop=0.0, oracle=1.0 across 3 repeats and preserves raw logs."""
    pkg = write_harbor_task_package(
        out_root=tmp_path / "tasks",
        task_id="click-test-1",
        title="Add helper",
        description="Add helper function.",
        repo_full_name="pallets/click",
        repo_url="https://github.com/pallets/click.git",
        base_commit="cf19179e8e2fd54c601378cec9e0d21bb12b6fb1",
        release_tag="8.5.1",
        license_name="BSD-3-Clause",
        feature_category="api_extension",
        difficulty=2,
        target_modules=["src/click/core.py"],
        seed=42,
        generator_model="fake-model",
        instruction_md="# Add helper\n\nImplement `click.core.helper()`.",
        patch_text="diff --git a/src/click/core.py b/src/click/core.py\n",
        test_file_path="tests/test_generated_feature.py",
        test_code="def test_a(): pass\ndef test_b(): pass\n",
        pass_to_pass_ids=["tests/test_base.py::test_ok"],
    )

    test_sh = (pkg / "tests" / "test.sh").read_text(encoding="utf-8")
    assert "p2p_outcomes_hash" in test_sh
    assert "f2p_outcomes" in test_sh
    assert "f2p_collection_error" in test_sh

    cmds: list[list[str]] = []

    def _mock_harbor(cmd: list[str]) -> subprocess.CompletedProcess[str]:
        cmds.append(cmd)
        if cmd[:2] == ["harbor", "lint"]:
            return subprocess.CompletedProcess(cmd, 0, stdout="lint OK\n", stderr="")
        agent = _parse_flag(cmd, "-a")
        repeats = int(_parse_flag(cmd, "-k"))
        out_dir = Path(_parse_flag(cmd, "-o"))
        job_name = _parse_flag(cmd, "--job-name")
        if agent == "nop":
            _write_fake_harbor_job(out_dir / job_name, repeats=repeats, rewards=[0.0] * repeats, f2p_passed=0, f2p_total=2)
        else:
            _write_fake_harbor_job(out_dir / job_name, repeats=repeats, rewards=[1.0] * repeats, f2p_passed=2, f2p_total=2)
        return subprocess.CompletedProcess(cmd, 0, stdout="done\n", stderr="")

    res = validate_harbor_task(
        pkg,
        repeats=3,
        logs_root=tmp_path / "logs",
        harbor_version="0.25.0",
        command_runner=_mock_harbor,
    )
    assert res.passed is True
    assert res.flaky is False
    assert res.nop.rewards == [0.0, 0.0, 0.0]
    assert res.oracle.rewards == [1.0, 1.0, 1.0]
    assert build_harbor_run_command(pkg, agent="nop", repeats=3, jobs_dir=tmp_path, job_name="nop")[2:6] == [
        "-p",
        str(pkg),
        "-a",
        "nop",
    ]
    assert (tmp_path / "logs" / "lint.log").is_file()
    assert (tmp_path / "logs" / "nop_cli.log").is_file()
    assert (tmp_path / "logs" / "oracle_cli.log").is_file()


def test_harbor_runner_detects_null_reward_collection_error_and_flaky_tests(tmp_path: Path) -> None:
    """Harbor validator rejects null rewards, import/collection errors at nop, and per-test flakiness."""
    pkg = tmp_path / "click-flaky"
    pkg.mkdir()

    def _flaky_and_crash_runner(cmd: list[str]) -> subprocess.CompletedProcess[str]:
        if cmd[:2] == ["harbor", "lint"]:
            return subprocess.CompletedProcess(cmd, 0, stdout="ok", stderr="")
        agent = _parse_flag(cmd, "-a")
        repeats = int(_parse_flag(cmd, "-k"))
        job_dir = Path(_parse_flag(cmd, "-o")) / _parse_flag(cmd, "--job-name")
        if agent == "nop":
            _write_fake_harbor_job(
                job_dir,
                repeats=repeats,
                rewards=[0.0, 0.0, 0.0],
                f2p_passed=0,
                f2p_collection_error=True,
            )
        else:
            _write_fake_harbor_job(
                job_dir,
                repeats=repeats,
                rewards=[1.0, None, 1.0],
                f2p_passed=2,
                per_attempt_f2p=[
                    {"test_a": "passed", "test_b": "passed"},
                    {"test_a": "passed", "test_b": "passed"},
                    {"test_a": "passed", "test_b": "failed"},
                ],
            )
        return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="error")

    res = validate_harbor_task(pkg, repeats=3, logs_root=tmp_path / "logs", command_runner=_flaky_and_crash_runner)
    assert res.passed is False
    assert res.nop.passed is False
    assert "import/collection error" in res.nop.failure_reason.lower()
    assert res.oracle.passed is False
    assert res.oracle.null_reward_count == 1
    assert res.flaky is True
    assert any("test_b" in item or "reward_drift" in item for item in res.flaky_tests)


class _HarborPipelineTestSandbox(BaseSandboxRunner):
    """Fast local sandbox runner checking `git apply` + pytest/mutmut/cov markers deterministically."""

    _PASS = b'<?xml version="1.0" encoding="utf-8"?><testsuite name="pytest" tests="1" failures="0" errors="0" time="0.05"><testcase classname="t" name="test_ac1" time="0.05"/></testsuite>'
    _FAIL = b'<?xml version="1.0" encoding="utf-8"?><testsuite name="pytest" tests="1" failures="1" errors="0" time="0.05"><testcase classname="t" name="test_ac1" time="0.05"><failure message="assert False">fail</failure></testcase></testsuite>'

    def run(
        self,
        workspace_dir: Path,
        command: str,
        *,
        config: SandboxConfig | None = None,
        extra_files: dict[str, bytes] | None = None,
        collect_paths: list[str] | None = None,
    ) -> SandboxResult:
        cfg = config or SandboxConfig()
        patch_bytes = (extra_files or {}).get("reference_solution.patch", b"")
        patch_txt = patch_bytes.decode("utf-8", errors="replace")

        if "git apply --check" in command:
            return SandboxResult(command=command, stdout="ok", stderr="", exit_code=0, duration_sec=0.01)
        if "os.getuid()" in command:
            return SandboxResult(command=command, stdout=f"uid=10001 tz=UTC seed={cfg.random_seed}\n", stderr="", exit_code=0, duration_sec=0.01)
        if "--cov-report=json:/tmp/cov.json" in command:
            cov_payload = {"files": {"src/click/core.py": {"executed_lines": list(range(1, 200)), "missing_lines": []}}}
            return SandboxResult(
                command=command,
                stdout="cov ok",
                stderr="",
                exit_code=0,
                duration_sec=0.01,
                collected_files={"/tmp/cov.json": json.dumps(cov_payload).encode("utf-8"), "/tmp/junit.xml": self._PASS},
            )
        if "FAIL_S6" in patch_txt or "FAIL_S4" in patch_txt:
            return SandboxResult(command=command, stdout="failed", stderr="", exit_code=1, duration_sec=0.01, collected_files={"/tmp/junit.xml": self._FAIL})
        if "tests_hidden" in command and "git apply reference_solution.patch" not in command:
            return SandboxResult(command=command, stdout="base fail", stderr="", exit_code=1, duration_sec=0.01, collected_files={"/tmp/junit.xml": self._FAIL})
        return SandboxResult(command=command, stdout="1 passed", stderr="", exit_code=0, duration_sec=0.01, collected_files={"/tmp/junit.xml": self._PASS})


def test_orchestrator_harbor_repair_loop_and_independent_solver_signal(tmp_path: Path) -> None:
    """Harbor oracle failures trigger automated repair, and failing S4 calibration stays a non-blocking signal."""
    repo_dir = tmp_path / "click"
    sha = _init_mini_click_git_repo(repo_dir)
    out_dir = tmp_path / "out"
    out_dir.mkdir(parents=True)

    oracle_calls = {"n": 0}

    def _harbor_cmd(cmd: list[str]) -> subprocess.CompletedProcess[str]:
        if cmd[:2] == ["harbor", "lint"]:
            return subprocess.CompletedProcess(cmd, 0, stdout="lint OK", stderr="")
        agent = _parse_flag(cmd, "-a")
        repeats = int(_parse_flag(cmd, "-k"))
        job_dir = Path(_parse_flag(cmd, "-o")) / _parse_flag(cmd, "--job-name")
        if agent == "nop":
            _write_fake_harbor_job(job_dir, repeats=repeats, rewards=[0.0] * repeats, f2p_passed=0, f2p_total=1)
        else:
            oracle_calls["n"] += 1
            if oracle_calls["n"] == 1:
                _write_fake_harbor_job(job_dir, repeats=repeats, rewards=[0.0] * repeats, f2p_passed=0, f2p_total=1)
            else:
                _write_fake_harbor_job(job_dir, repeats=repeats, rewards=[1.0] * repeats, f2p_passed=1, f2p_total=1)
        return subprocess.CompletedProcess(cmd, 0, stdout="ok", stderr="")

    def _responder(prompt: str) -> str:
        if "FeatureIdea schema" in prompt:
            return FeatureIdea(
                title="Add shout helper",
                category="api_extension",
                target_modules=["src/click/core.py"],
                estimated_difficulty=3,
                rationale="Expose shout helper.",
                summary="Add `shout(text: str) -> str` to `click.core`.",
                proposed_symbols=["shout"],
            ).model_dump_json()
        if "TaskSpec schema" in prompt:
            return TaskSpec(
                title="Add shout helper",
                background="Uppercase helper.",
                user_story="As a caller I want click.core.shout.",
                functional_requirements=["Add shout(text: str) -> str."],
                acceptance_criteria=[AcceptanceCriterion(id="AC-1", given="hi", when="shout('hi')", then="'HI'")],
                edge_cases=["Empty string stays empty."],
                pinned_interfaces=[PinnedInterface(kind="function", identifier="click.core.shout", signature_or_contract="def shout(text: str) -> str")],
            ).model_dump_json()
        if "WrongSolutionsBatch schema" in prompt:
            return WrongSolutionsBatch(
                implementations=[
                    WrongImplementation(kind="ignore_edge_case", edits=SolverFileEdits(reasoning="1", files=[FileEdit(path="src/click/core.py", content="# FAIL_S6 1\n")])),
                    WrongImplementation(kind="off_by_one", edits=SolverFileEdits(reasoning="2", files=[FileEdit(path="src/click/core.py", content="# FAIL_S6 2\n")])),
                    WrongImplementation(kind="missing_validation", edits=SolverFileEdits(reasoning="3", files=[FileEdit(path="src/click/core.py", content="# FAIL_S6 3\n")])),
                ]
            ).model_dump_json()
        if "ClarityDiagnosis schema" in prompt:
            return ClarityDiagnosis(classification="hard_task", reason="Difficult but unambiguous.", ambiguous_points=[]).model_dump_json()
        if "Calibration attempt" in prompt or "Independent solver" in prompt:
            return SolverFileEdits(reasoning="hard attempt fails", files=[FileEdit(path="src/click/core.py", content="# FAIL_S4\n")]).model_dump_json()
        if "SolverFileEdits schema" in prompt:
            return SolverFileEdits(
                reasoning="implement shout",
                files=[
                    FileEdit(
                        path="src/click/core.py",
                        action="replace",
                        search='def greet(name: str) -> str:\n    return f"hi {name}"',
                        replace='def greet(name: str) -> str:\n    return f"hi {name}"\n\ndef shout(text: str) -> str:\n    return text.upper()',
                    )
                ],
            ).model_dump_json()
        return GeneratedTestSuite(
            test_file_path="tests/test_generated_feature.py",
            test_code="def test_ac1(): assert True\n",
            traceability=[TraceabilityEntry(criterion_id="AC-1", test_names=["test_ac1"])],
        ).model_dump_json()

    engine = init_db(build_engine(f"sqlite:///{(tmp_path / 'p_c.db').as_posix()}"))
    repo_map = analyze_repository(repo_dir, repo_name="click", language="python", framework="pytest")
    settings = Settings(_env_file=None, llm_provider="fake", calibration_k=1, flakiness_runs=1, min_quality_score=60.0)

    with Session(engine) as session:
        repo_row = Repo(
            id="repo-click-pc",
            name="click",
            source_type="github",
            source_uri="https://github.com/pallets/click.git",
            local_path=str(repo_dir),
            base_commit=sha,
            language="python",
            framework="click-cli",
            test_command="pytest",
            baseline_status="passed",
            baseline_test_count=1,
            baseline_output="1 passed",
            repo_map_json=repo_map.model_dump_json(),
            loc_count=repo_map.total_loc,
        )
        session.add(repo_row)
        session.commit()
        session.refresh(repo_row)

        orch = PipelineOrchestrator(
            session=session,
            llm=LLMClient(FakeLLMClient(responder=_responder, default_cost_usd=0.01), session, settings),
            sandbox=_HarborPipelineTestSandbox(),
            settings=settings,
            max_repair_retries=1,
            harbor_command_runner=_harbor_cmd,
        )
        _, tasks = orch.generate_batch(
            repo_row,
            count=1,
            seed=42,
            flakiness_runs=1,
            tasks_root=out_dir,
            export_format="harbor",
            run_soft_gates=True,
            harbor_validate="required",
            harbor_repeats=3,
        )
        t = tasks[0]
        assert oracle_calls["n"] == 2
        assert t.curation_status == "validated"
        metrics = json.loads(t.metrics_json)
        assert metrics["harbor_cli_verified"] is True
        assert metrics["independent_solver"]["passed"] is False
        assert metrics["independent_solver"]["difficulty_signal"] == "hard_unsolved_by_baseline"
        assert metrics["independent_solver"]["cost_usd"] > 0.0
        attempts = session.exec(Attempt.__table__.select()).all()
        assert len(attempts) == 1
    engine.dispose()

    evidence = validate_harbor_output_dir(
        out_dir,
        evidence_dir=tmp_path / "evidence",
        repeats=3,
        require_harbor=True,
        command_runner=_harbor_cmd,
    )
    assert evidence["all_passed"] is True
    ev_dir = tmp_path / "evidence"
    assert (ev_dir / "SUMMARY.md").is_file()
    assert (ev_dir / "FAILURE_CASES.md").is_file()
    assert (ev_dir / "MANUAL_FIXES.md").read_text(encoding="utf-8").strip().endswith("none")
    assert (ev_dir / "EVIDENCE_PACK.md").is_file()
    assert (ev_dir / "raw_logs" / t.id / "oracle_cli.log").is_file()


def test_harbor_repeatability_and_validate_cli_missing_prereqs(tmp_path: Path, monkeypatch, capsys) -> None:
    """Repeatability matches for identical seeds, diverges for alt seed, and CLI `validate` fails cleanly without Docker/Harbor."""
    cache_root = tmp_path / "cache"
    repo_dir = cache_root / "click"
    sha = _init_mini_click_git_repo(repo_dir)

    def _responder(prompt: str) -> str:
        import re

        seed_m = re.search(r"Seed:\s*(\d+)", prompt)
        s_val = int(seed_m.group(1)) if seed_m else 42
        cat_m = re.search(r"Target category:\s*([a-z_]+)", prompt)
        cat = cat_m.group(1) if cat_m else "api_extension"
        sym = f"feat_s{s_val}"
        if "FeatureIdea schema" in prompt:
            return FeatureIdea(
                title=f"Feature {sym}",
                category=cat,
                target_modules=["src/click/core.py"],
                estimated_difficulty=2,
                rationale=f"Deterministic {sym}.",
                summary=f"Add {sym}() helper.",
                proposed_symbols=[sym],
            ).model_dump_json()
        if "TaskSpec schema" in prompt:
            import re as _re

            tm = _re.search(r'"title":\s*"([^"]+)"', prompt)
            title = tm.group(1) if tm else "Feature"
            suffix = title.split()[-1]
            return TaskSpec(
                title=title,
                background=f"bg {suffix}",
                user_story=f"story {suffix}",
                functional_requirements=[f"Add {suffix}."],
                acceptance_criteria=[AcceptanceCriterion(id="AC-1", given="g", when=f"{suffix}()", then="ok")],
                edge_cases=["Edge"],
                pinned_interfaces=[PinnedInterface(kind="function", identifier=f"click.core.{suffix}", signature_or_contract=f"def {suffix}() -> bool")],
            ).model_dump_json()
        if "SolverFileEdits schema" in prompt:
            import re as _re

            hm = _re.search(r"^#\s+Feature\s+(feat_s\d+)", prompt, _re.MULTILINE)
            suffix = hm.group(1) if hm else "feat_s42"
            return SolverFileEdits(
                reasoning=suffix,
                files=[
                    FileEdit(
                        path="src/click/core.py",
                        action="replace",
                        search='def greet(name: str) -> str:\n    return f"hi {name}"',
                        replace=f'def greet(name: str) -> str:\n    return f"hi {{name}}"\n\ndef {suffix}() -> bool:\n    return True',
                    )
                ],
            ).model_dump_json()
        if "GeneratedTestSuite schema" in prompt:
            import re as _re

            hm = _re.search(r"^#\s+Feature\s+(feat_s\d+)", prompt, _re.MULTILINE)
            suffix = hm.group(1) if hm else "feat_s42"
            return GeneratedTestSuite(
                test_file_path="tests/test_generated_feature.py",
                test_code=f"import click.core\n\n\ndef test_ac1():\n    assert getattr(click.core, '{suffix}')() is True\n",
                traceability=[TraceabilityEntry(criterion_id="AC-1", test_names=["test_ac1"])],
            ).model_dump_json()
        return GeneratedTestSuite(
            test_file_path="tests/test_generated_feature.py",
            test_code="def test_ac1(): assert True\n",
            traceability=[TraceabilityEntry(criterion_id="AC-1", test_names=["test_ac1"])],
        ).model_dump_json()

    def _ok_harbor(cmd: list[str]) -> subprocess.CompletedProcess[str]:
        if cmd[:2] == ["harbor", "lint"]:
            return subprocess.CompletedProcess(cmd, 0, stdout="ok", stderr="")
        agent = _parse_flag(cmd, "-a")
        repeats = int(_parse_flag(cmd, "-k"))
        job_dir = Path(_parse_flag(cmd, "-o")) / _parse_flag(cmd, "--job-name")
        if agent == "nop":
            _write_fake_harbor_job(job_dir, repeats=repeats, rewards=[0.0] * repeats, f2p_passed=0, f2p_total=1)
        else:
            _write_fake_harbor_job(job_dir, repeats=repeats, rewards=[1.0] * repeats, f2p_passed=1, f2p_total=1)
        return subprocess.CompletedProcess(cmd, 0, stdout="ok", stderr="")

    rep = run_harbor_repeatability_experiment(
        repo_arg="click",
        commit=sha,
        count=2,
        seed=42,
        alt_seed=99,
        out_dir=tmp_path / "rep",
        sandbox_runner=_HarborPipelineTestSandbox(),
        sandbox_mode="local",
        cache_dir=cache_root,
        settings=Settings(_env_file=None, llm_provider="fake"),
        provider_factory=lambda _s: FakeLLMClient(responder=_responder),
        harbor_validate="required",
        harbor_repeats=3,
        harbor_command_runner=_ok_harbor,
    )
    assert rep["same_seed_exact_match"] is True
    assert rep["alt_seed_distinct_tasks"] is True
    assert (tmp_path / "rep" / "REPEATABILITY.md").is_file()
    assert (tmp_path / "rep" / "repeatability_report.json").is_file()

    # CLI validate must fail cleanly with fix hint when Harbor / Docker are absent
    monkeypatch.setattr("app.validation.harbor_runner.shutil.which", lambda _name: None)
    rc = cli_main(["validate", "--tasks-dir", str(tmp_path / "rep" / "seed_42_run1"), "--out", str(tmp_path / "ev_fail")])
    err = capsys.readouterr().err
    assert rc == 2
    assert "docker" in err.lower() and "harbor" in err.lower()
