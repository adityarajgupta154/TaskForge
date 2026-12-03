"""Unit tests for sandbox validation gates H1-H6, H8, including negative cases."""

import json
import shutil
import subprocess
from collections import deque
from pathlib import Path
from typing import Callable

import pytest

from app.sandbox.base import BaseSandboxRunner, SandboxConfig, SandboxError, SandboxResult
from app.sandbox.docker_runner import DockerSandboxRunner
from app.validation.validator import Validator

_PASS_XML = b"""<?xml version="1.0" encoding="utf-8"?>
<testsuite name="pytest" tests="2" failures="0" errors="0" time="0.12">
  <testcase classname="tests.test_a" name="test_one" time="0.06" />
  <testcase classname="tests.test_a" name="test_two" time="0.06" />
</testsuite>"""

_FAIL_ASSERT_XML = b"""<?xml version="1.0" encoding="utf-8"?>
<testsuite name="pytest" tests="2" failures="1" errors="0" time="0.12">
  <testcase classname="tests.test_hidden" name="test_discount" time="0.06">
    <failure message="assert 404 == 201">AssertionError</failure>
  </testcase>
  <testcase classname="tests.test_hidden" name="test_apply" time="0.06" />
</testsuite>"""

_IMPORT_ERR_XML = b"""<?xml version="1.0" encoding="utf-8"?>
<testsuite name="pytest" tests="1" failures="0" errors="1" time="0.02">
  <testcase classname="" name="tests_hidden.test_discount">
    <error message="collection failure">ImportError: cannot import name 'discount'</error>
  </testcase>
</testsuite>"""


class FakeSandboxRunner(BaseSandboxRunner):
    """Deterministic in-memory sandbox runner for testing gate logic."""

    def __init__(self, handler: Callable[[str, int, SandboxConfig], SandboxResult]) -> None:
        self.handler = handler
        self.commands: list[str] = []

    def run(
        self,
        workspace_dir: Path,
        command: str,
        *,
        config: SandboxConfig | None = None,
        extra_files: dict[str, bytes] | None = None,
        collect_paths: list[str] | None = None,
    ) -> SandboxResult:
        self.commands.append(command)
        return self.handler(command, len(self.commands), config or SandboxConfig())


def _create_sample_task_dir(tmp_path: Path) -> Path:
    task_dir = tmp_path / "task-sample"
    (task_dir / "repo_base" / "tests").mkdir(parents=True)
    (task_dir / "tests").mkdir(parents=True)
    (task_dir / "task.json").write_text(
        json.dumps({"task_id": "task-sample", "status": "draft"}),
        encoding="utf-8",
    )
    (task_dir / "reference_solution.patch").write_text(
        "diff --git a/a.py b/a.py\n--- a/a.py\n+++ b/a.py\n@@ -1 +1 @@\n-x=1\n+x=2\n",
        encoding="utf-8",
    )
    (task_dir / "tests" / "test_feature.py").write_text("def test_x(): assert True\n", encoding="utf-8")
    return task_dir


def _healthy_handler(command: str, _call_no: int, cfg: SandboxConfig) -> SandboxResult:
    if "git apply --check" in command:
        return SandboxResult(command=command, stdout="ok", stderr="", exit_code=0, duration_sec=0.05)
    if "os.getuid()" in command:
        return SandboxResult(
            command=command,
            stdout=f"uid=10001 tz=UTC seed={cfg.random_seed}\n",
            stderr="",
            exit_code=0,
            duration_sec=0.02,
        )
    if "tests_hidden" in command and "git apply reference_solution.patch" not in command:
        return SandboxResult(
            command=command,
            stdout="",
            stderr="",
            exit_code=1,
            duration_sec=0.1,
            collected_files={"/tmp/junit.xml": _FAIL_ASSERT_XML},
        )
    return SandboxResult(
        command=command,
        stdout="",
        stderr="",
        exit_code=0,
        duration_sec=0.1,
        collected_files={"/tmp/junit.xml": _PASS_XML},
    )


def test_validator_all_gates_pass_and_writes_artifacts(tmp_path: Path) -> None:
    """Validator passes H1-H6 & H8, writes validation_report.json, run.sh, and updates task.json."""
    task_dir = _create_sample_task_dir(tmp_path)
    runner = FakeSandboxRunner(_healthy_handler)

    report = Validator(runner=runner).validate_task_dir(task_dir, flakiness_runs=5)
    assert report.passed is True
    assert report.failed_gate is None
    assert [g.gate_code for g in report.gates] == ["H1", "H8", "H2", "H3", "H4", "H5", "H6"]
    assert all(g.passed for g in report.gates)

    assert (task_dir / "validation_report.json").is_file()
    run_sh = (task_dir / "run.sh").read_bytes()
    assert b"\r\n" not in run_sh
    assert b"--network none" in run_sh

    updated_meta = json.loads((task_dir / "task.json").read_text(encoding="utf-8"))
    assert updated_meta["status"] == "validated"
    assert updated_meta["gates"]["H5"] is True


def test_h4_fails_when_patch_breaks_existing_test(tmp_path: Path) -> None:
    """Negative case: patch breaking an existing test must fail H4 and stop."""
    task_dir = _create_sample_task_dir(tmp_path)

    def _break_existing(command: str, call_no: int, cfg: SandboxConfig) -> SandboxResult:
        if "git apply reference_solution.patch && pytest" in command and "tests_hidden" not in command:
            return SandboxResult(
                command=command,
                stdout="",
                stderr="",
                exit_code=1,
                duration_sec=0.1,
                collected_files={"/tmp/junit.xml": _FAIL_ASSERT_XML},
            )
        return _healthy_handler(command, call_no, cfg)

    report = Validator(runner=FakeSandboxRunner(_break_existing)).validate_task_dir(task_dir)
    assert report.passed is False
    assert report.failed_gate == "H4"
    statuses = {g.gate_code: g.passed for g in report.gates}
    assert statuses["H1"] is True
    assert statuses["H2"] is True
    assert statuses["H3"] is True
    assert statuses["H4"] is False
    assert statuses["H5"] is False


def test_h5_fails_on_flaky_test(tmp_path: Path) -> None:
    """Negative case: flaky test failing on 3rd of 5 repeated runs must fail H5."""
    task_dir = _create_sample_task_dir(tmp_path)
    flaky_outcomes = deque([0, 0, 1, 0, 0])

    def _flaky_handler(command: str, call_no: int, cfg: SandboxConfig) -> SandboxResult:
        if "tests tests_hidden" in command:
            code = flaky_outcomes.popleft()
            xml = _PASS_XML if code == 0 else _FAIL_ASSERT_XML
            return SandboxResult(
                command=command,
                stdout="",
                stderr="",
                exit_code=code,
                duration_sec=0.1,
                collected_files={"/tmp/junit.xml": xml},
            )
        return _healthy_handler(command, call_no, cfg)

    report = Validator(runner=FakeSandboxRunner(_flaky_handler)).validate_task_dir(task_dir, flakiness_runs=5)
    assert report.passed is False
    assert report.failed_gate == "H5"


def test_h2_fails_on_import_error_or_already_passing_base(tmp_path: Path) -> None:
    """Negative case: ImportError during H2 collection fails H2 instead of counting as fail-to-pass."""
    task_dir = _create_sample_task_dir(tmp_path)

    def _import_error(command: str, call_no: int, cfg: SandboxConfig) -> SandboxResult:
        if "tests_hidden" in command and "git apply reference_solution.patch" not in command:
            return SandboxResult(
                command=command,
                stdout="",
                stderr="ImportError: cannot import name 'discount'",
                exit_code=2,
                duration_sec=0.05,
                collected_files={"/tmp/junit.xml": _IMPORT_ERR_XML},
            )
        return _healthy_handler(command, call_no, cfg)

    report = Validator(runner=FakeSandboxRunner(_import_error)).validate_task_dir(task_dir)
    assert report.passed is False
    assert report.failed_gate == "H2"


def test_h8_fails_on_bad_patch(tmp_path: Path) -> None:
    """Negative case: patch failing git apply --check fails H8 immediately after H1."""
    task_dir = _create_sample_task_dir(tmp_path)

    def _bad_patch(command: str, call_no: int, cfg: SandboxConfig) -> SandboxResult:
        if "git apply --check" in command:
            return SandboxResult(command=command, stdout="", stderr="error: patch failed", exit_code=1, duration_sec=0.05)
        return _healthy_handler(command, call_no, cfg)

    report = Validator(runner=FakeSandboxRunner(_bad_patch)).validate_task_dir(task_dir)
    assert report.passed is False
    assert report.failed_gate == "H8"


def test_h6_fails_on_root_or_networked_config(tmp_path: Path) -> None:
    """Negative case: H6 rejects non-isolated network configuration."""
    task_dir = _create_sample_task_dir(tmp_path)
    bad_cfg = SandboxConfig(network="bridge")

    report = Validator(runner=FakeSandboxRunner(_healthy_handler)).validate_task_dir(
        task_dir,
        flakiness_runs=2,
        sandbox_config=bad_cfg,
    )
    assert report.passed is False
    assert report.failed_gate == "H6"


def test_docker_runner_reports_missing_docker_cleanly(tmp_path: Path) -> None:
    """DockerSandboxRunner raises SandboxError when docker binary is absent."""
    runner = DockerSandboxRunner(docker_bin="nonexistent-docker-bin-xyz")
    with pytest.raises(SandboxError, match="not found"):
        runner.run(tmp_path, "pytest")


def test_golden_task_patch_applies_cleanly_to_repo_base(tmp_path: Path) -> None:
    """Verify the hand-written shop-discount-golden patch applies cleanly to repo_base."""
    golden_dir = Path(__file__).resolve().parents[2] / "tasks" / "shop-discount-golden"
    assert (golden_dir / "requirements.md").is_file()
    assert (golden_dir / "reference_solution.patch").is_file()
    assert (golden_dir / "tests" / "test_discount_codes.py").is_file()

    work = tmp_path / "repo_base"
    shutil.copytree(golden_dir / "repo_base", work)
    proc = subprocess.run(
        ["git", "apply", "--check", str(golden_dir / "reference_solution.patch")],
        cwd=work,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr
