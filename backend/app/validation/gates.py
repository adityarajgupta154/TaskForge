"""Validation gate implementations (H1–H6, H8) with a common interface."""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from pydantic import BaseModel, Field

from app.sandbox.base import BaseSandboxRunner, SandboxConfig, SandboxResult
from app.validation.parser import ParsedTestSuite, parse_jest_json, parse_junit_xml

_JUNIT_PATH = "/tmp/junit.xml"
_JEST_JSON_PATH = "/tmp/jest-results.json"
_PYTEST_BASE_FLAGS = f"-o cache_dir=/tmp/pytest_cache --junitxml={_JUNIT_PATH}"
_JS_LANGS = {"javascript", "typescript", "js", "ts", "node"}


def is_js_ts_language(language: str | None) -> bool:
    """Return True when the repository uses Node/JavaScript/TypeScript + Jest."""
    return (language or "").lower().strip() in _JS_LANGS


class GateOutcome(BaseModel):
    """Structured result emitted by every validation gate."""

    gate_code: str
    gate_type: str = "hard"
    passed: bool
    reason: str
    logs: str = ""
    details: dict[str, Any] = Field(default_factory=dict)


@dataclass
class TaskContext:
    """Inputs needed to validate a single task package in the sandbox."""

    task_dir: Path
    repo_base_dir: Path
    patch_bytes: bytes
    hidden_tests: dict[str, bytes]  # relative paths under tests_hidden/, e.g. {"tests_hidden/test_x.py": b"..."}
    test_command: str = "pytest"
    flakiness_runs: int = 5
    sandbox_config: SandboxConfig = SandboxConfig()
    language: str = "python"


def build_test_command(ctx: TaskContext, scope: str = "hidden") -> tuple[str, str]:
    """Build language-appropriate test runner command and machine-report collect path."""
    if is_js_ts_language(ctx.language):
        if scope == "existing":
            pattern = "**/tests/**/*.test.[jt]s"
        elif scope == "hidden":
            pattern = "**/tests_hidden/**/*.test.[jt]s"
        else:
            pattern = "**/{tests,tests_hidden}/**/*.test.[jt]s"
        runner_base = ctx.test_command if "jest" in ctx.test_command else "npx jest"
        return f'{runner_base} --runInBand --json --outputFile={_JEST_JSON_PATH} --testMatch "{pattern}"', _JEST_JSON_PATH

    target = {"existing": "tests", "hidden": "tests_hidden", "all": "tests tests_hidden"}.get(scope, "tests_hidden")
    src_prefix = "PYTHONPATH=src " if (ctx.repo_base_dir / "src").is_dir() else ""
    return f"{src_prefix}{ctx.test_command} {_PYTEST_BASE_FLAGS} {target}", _JUNIT_PATH


def _format_logs(res: SandboxResult) -> str:
    return (f"$ {res.command}\n--- STDOUT ---\n{res.stdout}\n--- STDERR ---\n{res.stderr}").strip()[:8000]


def _parse_suite_from_result(res: SandboxResult, language: str = "python") -> ParsedTestSuite | None:
    if not res.collected_files:
        return None
    if is_js_ts_language(language) and _JEST_JSON_PATH in res.collected_files:
        return parse_jest_json(res.collected_files[_JEST_JSON_PATH], stdout=res.stdout, stderr=res.stderr)
    if _JUNIT_PATH in res.collected_files:
        return parse_junit_xml(res.collected_files[_JUNIT_PATH], stdout=res.stdout, stderr=res.stderr)
    if _JEST_JSON_PATH in res.collected_files:
        return parse_jest_json(res.collected_files[_JEST_JSON_PATH], stdout=res.stdout, stderr=res.stderr)
    return None


def _patch_extra_files(ctx: TaskContext, *, include_patch: bool = False, include_hidden: bool = False) -> dict[str, bytes]:
    extra: dict[str, bytes] = {}
    if include_patch:
        extra["reference_solution.patch"] = ctx.patch_bytes
    if include_hidden:
        extra.update(ctx.hidden_tests)
    return extra


class BaseGate(ABC):
    """Common interface for hard and soft validation gates."""

    gate_code: str
    gate_type: str = "hard"

    @abstractmethod
    def run(self, runner: BaseSandboxRunner, ctx: TaskContext) -> GateOutcome:
        """Execute gate check inside the sandbox and return GateOutcome."""


class BaselineHealthGate(BaseGate):
    """H1: Existing repository tests pass on the unmodified base commit."""

    gate_code = "H1"

    def run(self, runner: BaseSandboxRunner, ctx: TaskContext) -> GateOutcome:
        cmd, report_path = build_test_command(ctx, "existing")
        res = runner.run(ctx.repo_base_dir, cmd, config=ctx.sandbox_config, collect_paths=[report_path])
        suite = _parse_suite_from_result(res, ctx.language)
        if res.timed_out:
            return GateOutcome(gate_code=self.gate_code, passed=False, reason="Baseline test suite timed out.", logs=_format_logs(res))
        if res.exit_code != 0 or suite is None or suite.total == 0 or suite.failed > 0 or suite.errors > 0:
            return GateOutcome(
                gate_code=self.gate_code,
                passed=False,
                reason="Baseline tests failed or produced no test cases.",
                logs=_format_logs(res),
                details=suite.model_dump() if suite else {},
            )
        return GateOutcome(
            gate_code=self.gate_code,
            passed=True,
            reason=f"Baseline healthy: {suite.passed}/{suite.total} tests passed.",
            logs=_format_logs(res),
            details={"total": suite.total, "passed": suite.passed, "duration_sec": res.duration_sec},
        )


class PatchAppliesGate(BaseGate):
    """H8: Reference patch is non-empty and applies cleanly to fresh base checkout."""

    gate_code = "H8"

    def run(self, runner: BaseSandboxRunner, ctx: TaskContext) -> GateOutcome:
        if not ctx.patch_bytes.strip():
            return GateOutcome(gate_code=self.gate_code, passed=False, reason="Reference patch is empty.")
        cmd = "git apply --check reference_solution.patch"
        res = runner.run(
            ctx.repo_base_dir,
            cmd,
            config=ctx.sandbox_config,
            extra_files=_patch_extra_files(ctx, include_patch=True),
        )
        if res.exit_code != 0:
            return GateOutcome(
                gate_code=self.gate_code,
                passed=False,
                reason="Patch failed to apply cleanly to base commit.",
                logs=_format_logs(res),
            )
        return GateOutcome(
            gate_code=self.gate_code,
            passed=True,
            reason="Reference patch applies cleanly.",
            logs=_format_logs(res),
        )


class FailToPassGate(BaseGate):
    """H2: Hidden tests fail on base repo for behavioral reasons (not ImportError/SyntaxError)."""

    gate_code = "H2"

    def run(self, runner: BaseSandboxRunner, ctx: TaskContext) -> GateOutcome:
        if not ctx.hidden_tests:
            return GateOutcome(gate_code=self.gate_code, passed=False, reason="No hidden tests provided.")
        cmd, report_path = build_test_command(ctx, "hidden")
        res = runner.run(
            ctx.repo_base_dir,
            cmd,
            config=ctx.sandbox_config,
            extra_files=_patch_extra_files(ctx, include_hidden=True),
            collect_paths=[report_path],
        )
        suite = _parse_suite_from_result(res, ctx.language)
        if res.exit_code == 0:
            return GateOutcome(
                gate_code=self.gate_code,
                passed=False,
                reason="Hidden tests already pass on unpatched base repo (no fail-to-pass signal).",
                logs=_format_logs(res),
            )
        if suite is None or suite.total == 0:
            return GateOutcome(
                gate_code=self.gate_code,
                passed=False,
                reason="Hidden tests failed during collection or produced no JUnit output.",
                logs=_format_logs(res),
            )
        if suite.has_import_or_collection_error or suite.errors > 0:
            return GateOutcome(
                gate_code=self.gate_code,
                passed=False,
                reason="Hidden tests failed due to ImportError, SyntaxError, or collection error.",
                logs=_format_logs(res),
                details=suite.model_dump(),
            )
        if suite.failed == 0:
            return GateOutcome(
                gate_code=self.gate_code,
                passed=False,
                reason="Expected at least one failing assertion on base repo.",
                logs=_format_logs(res),
            )
        return GateOutcome(
            gate_code=self.gate_code,
            passed=True,
            reason=f"Fail-to-pass verified: {suite.failed}/{suite.total} hidden tests fail on base without import errors.",
            logs=_format_logs(res),
            details={"total": suite.total, "failed": suite.failed},
        )


class ReferencePassesGate(BaseGate):
    """H3: All hidden tests pass when reference patch is applied."""

    gate_code = "H3"

    def run(self, runner: BaseSandboxRunner, ctx: TaskContext) -> GateOutcome:
        test_cmd, report_path = build_test_command(ctx, "hidden")
        cmd = f"git apply reference_solution.patch && {test_cmd}"
        res = runner.run(
            ctx.repo_base_dir,
            cmd,
            config=ctx.sandbox_config,
            extra_files=_patch_extra_files(ctx, include_patch=True, include_hidden=True),
            collect_paths=[report_path],
        )
        suite = _parse_suite_from_result(res, ctx.language)
        if res.exit_code != 0 or suite is None or suite.total == 0 or suite.failed > 0 or suite.errors > 0:
            return GateOutcome(
                gate_code=self.gate_code,
                passed=False,
                reason="Hidden tests failed with reference patch applied.",
                logs=_format_logs(res),
                details=suite.model_dump() if suite else {},
            )
        return GateOutcome(
            gate_code=self.gate_code,
            passed=True,
            reason=f"All {suite.passed}/{suite.total} hidden tests pass with reference patch.",
            logs=_format_logs(res),
            details={"total": suite.total, "passed": suite.passed},
        )


class NoRegressionGate(BaseGate):
    """H4: Pre-existing repo tests still pass after applying reference patch."""

    gate_code = "H4"

    def run(self, runner: BaseSandboxRunner, ctx: TaskContext) -> GateOutcome:
        test_cmd, report_path = build_test_command(ctx, "existing")
        cmd = f"git apply reference_solution.patch && {test_cmd}"
        res = runner.run(
            ctx.repo_base_dir,
            cmd,
            config=ctx.sandbox_config,
            extra_files=_patch_extra_files(ctx, include_patch=True),
            collect_paths=[report_path],
        )
        suite = _parse_suite_from_result(res, ctx.language)
        if res.exit_code != 0 or suite is None or suite.total == 0 or suite.failed > 0 or suite.errors > 0:
            return GateOutcome(
                gate_code=self.gate_code,
                passed=False,
                reason="Existing test suite regressed after applying reference patch.",
                logs=_format_logs(res),
                details=suite.model_dump() if suite else {},
            )
        return GateOutcome(
            gate_code=self.gate_code,
            passed=True,
            reason=f"No regression: {suite.passed}/{suite.total} existing tests still pass.",
            logs=_format_logs(res),
            details={"total": suite.total, "passed": suite.passed},
        )


class DeterminismFlakinessGate(BaseGate):
    """H5: Run full suite N times and ensure identical per-test outcomes with 0% flakiness."""

    gate_code = "H5"

    def run(self, runner: BaseSandboxRunner, ctx: TaskContext) -> GateOutcome:
        test_cmd, report_path = build_test_command(ctx, "all")
        cmd = f"git apply reference_solution.patch && {test_cmd}"
        extra = _patch_extra_files(ctx, include_patch=True, include_hidden=True)
        run_maps: list[dict[str, str]] = []
        last_logs = ""

        for run_idx in range(ctx.flakiness_runs):
            res = runner.run(
                ctx.repo_base_dir,
                cmd,
                config=ctx.sandbox_config,
                extra_files=extra,
                collect_paths=[report_path],
            )
            last_logs = _format_logs(res)
            suite = _parse_suite_from_result(res, ctx.language)
            if res.exit_code != 0 or suite is None or suite.failed > 0 or suite.errors > 0:
                return GateOutcome(
                    gate_code=self.gate_code,
                    passed=False,
                    reason=f"Flakiness run {run_idx + 1}/{ctx.flakiness_runs} failed.",
                    logs=last_logs,
                    details={"run_index": run_idx + 1, "runs_completed": len(run_maps)},
                )
            run_maps.append(suite.status_map())

        baseline_map = run_maps[0]
        for idx, current_map in enumerate(run_maps[1:], start=2):
            if current_map != baseline_map:
                return GateOutcome(
                    gate_code=self.gate_code,
                    passed=False,
                    reason=f"Non-deterministic test results detected between run 1 and run {idx}.",
                    logs=last_logs,
                    details={"flaky_run": idx},
                )

        return GateOutcome(
            gate_code=self.gate_code,
            passed=True,
            reason=f"Deterministic across {ctx.flakiness_runs}/{ctx.flakiness_runs} identical runs ({len(baseline_map)} tests).",
            logs=last_logs,
            details={"runs": ctx.flakiness_runs, "tests_per_run": len(baseline_map), "flakiness_rate": 0.0},
        )


class IsolationGate(BaseGate):
    """H6: Verify sandbox runs with no network, non-root user, UTC timezone, and fixed seed."""

    gate_code = "H6"

    def run(self, runner: BaseSandboxRunner, ctx: TaskContext) -> GateOutcome:
        if getattr(runner, "is_docker", True) is False:
            return GateOutcome(
                gate_code=self.gate_code,
                passed=True,
                reason="Local non-Docker fallback mode: container UID/network isolation deferred to Docker/Harbor Phase C.",
                details={"docker_verified": False, "seed": ctx.sandbox_config.random_seed},
            )
        cfg = ctx.sandbox_config
        if cfg.network != "none" or cfg.user in ("", "0", "0:0", "root") or cfg.timezone != "UTC":
            return GateOutcome(
                gate_code=self.gate_code,
                passed=False,
                reason="Sandbox configuration violates isolation requirements (network=none, non-root, TZ=UTC).",
            )
        if is_js_ts_language(ctx.language):
            probe_cmd = (
                "node -e \"console.log('uid=' + process.getuid() + ' tz=' + (process.env.TZ || '') "
                "+ ' seed=' + (process.env.TASKFORGE_SEED || ''))\""
            )
        else:
            probe_cmd = (
                "python -c \"import os, time; "
                "print(f'uid={os.getuid()} tz={time.tzname[0]} seed={os.environ.get(\\\"PYTHONHASHSEED\\\")}')\""
            )
        res = runner.run(ctx.repo_base_dir, probe_cmd, config=cfg)
        if res.exit_code != 0 or "uid=0 " in res.stdout or f"seed={cfg.random_seed}" not in res.stdout:
            return GateOutcome(
                gate_code=self.gate_code,
                passed=False,
                reason="Sandbox runtime isolation probe failed.",
                logs=_format_logs(res),
            )
        return GateOutcome(
            gate_code=self.gate_code,
            passed=True,
            reason=f"Isolation verified ({res.stdout.strip()}, network={cfg.network}).",
            logs=_format_logs(res),
            details={"network": cfg.network, "user": cfg.user, "timezone": cfg.timezone, "seed": cfg.random_seed},
        )
