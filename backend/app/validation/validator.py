"""Task package validator orchestrating hard gates and generating reports + run.sh."""

import json
import time
from datetime import datetime, timezone
from pathlib import Path
from pydantic import BaseModel

from app.sandbox.base import BaseSandboxRunner, SandboxConfig, sandbox_image_for_language
from app.sandbox.docker_runner import DockerSandboxRunner
from app.validation.gates import (
    BaseGate,
    BaselineHealthGate,
    DeterminismFlakinessGate,
    FailToPassGate,
    GateOutcome,
    IsolationGate,
    NoRegressionGate,
    PatchAppliesGate,
    ReferencePassesGate,
    TaskContext,
    is_js_ts_language,
)


class ValidationReport(BaseModel):
    """Full validation verdict persisted to validation_report.json."""

    task_id: str
    passed: bool
    failed_gate: str | None = None
    duration_sec: float
    flakiness_runs: int
    validated_at: str
    gates: list[GateOutcome]


def _load_hidden_tests(tests_dir: Path) -> dict[str, bytes]:
    """Read all files inside task/tests/ mapped under tests_hidden/ inside sandbox."""
    if not tests_dir.exists():
        return {}
    files: dict[str, bytes] = {}
    for file_path in sorted(tests_dir.rglob("*")):
        if file_path.is_file() and "__pycache__" not in file_path.parts:
            rel = file_path.relative_to(tests_dir).as_posix()
            files[f"tests_hidden/{rel}"] = file_path.read_bytes()
    return files


def _build_run_sh(
    task_id: str,
    sandbox_cfg: SandboxConfig,
    flakiness_runs: int,
    *,
    language: str = "python",
) -> str:
    """Render reproducible LF-only run.sh script for a task package."""
    if is_js_ts_language(language):
        existing_cmd = 'npx jest --runInBand --testMatch "**/tests/**/*.test.[jt]s"'
        hidden_cmd = 'npx jest --runInBand --testMatch "**/tests_hidden/**/*.test.[jt]s"'
        all_cmd = 'npx jest --runInBand --testMatch "**/{tests,tests_hidden}/**/*.test.[jt]s"'
    else:
        existing_cmd = "pytest -o cache_dir=/tmp/pytest_cache tests"
        hidden_cmd = "pytest -o cache_dir=/tmp/pytest_cache tests_hidden"
        all_cmd = "pytest -o cache_dir=/tmp/pytest_cache tests tests_hidden"

    lines = [
        "#!/usr/bin/env sh",
        "set -eu",
        'TASK_DIR="$(cd "$(dirname "$0")" && pwd)"',
        f'IMAGE="${{TASKFORGE_IMAGE:-{sandbox_cfg.image}}}"',
        "",
        f'echo "Validating task: {task_id} in isolated Docker sandbox..."',
        "docker run --rm \\",
        f"  --network {sandbox_cfg.network} \\",
        f"  --cpus {sandbox_cfg.cpu_limit} \\",
        f"  --memory {sandbox_cfg.memory_limit} \\",
        f"  --user {sandbox_cfg.user} \\",
        f"  -e TZ={sandbox_cfg.timezone} \\",
        f"  -e PYTHONHASHSEED={sandbox_cfg.random_seed} \\",
        f"  -e TASKFORGE_SEED={sandbox_cfg.random_seed} \\",
        '  -v "$TASK_DIR:/task_ro:ro" \\',
        '  "$IMAGE" \\',
        "  sh -c '",
        "    set -eu",
        "    cp -r /task_ro/repo_base /tmp/work",
        "    cp -r /task_ro/tests /tmp/work/tests_hidden",
        "    cd /tmp/work",
        '    echo "[H1] Baseline health"',
        f"    {existing_cmd}",
        '    echo "[H8] Patch check"',
        "    git apply --check /task_ro/reference_solution.patch",
        '    echo "[H2] Fail-to-pass on base"',
        f"    if {hidden_cmd}; then",
        '      echo "ERROR: hidden tests passed on base" >&2; exit 1',
        "    fi",
        '    echo "[H3/H4] Apply patch and run all tests"',
        "    git apply /task_ro/reference_solution.patch",
        f'    i=1; while [ "$i" -le {flakiness_runs} ]; do',
        '      echo "[H5] Run $i"',
        f"      {all_cmd}",
        "      i=$((i + 1))",
        "    done",
        "  '",
        'echo "ALL HARD GATES PASSED"',
        "",
    ]
    return "\n".join(lines)


class Validator:
    """Executes hard gates sequentially, stops on first failure, and writes artifacts."""

    def __init__(
        self,
        runner: BaseSandboxRunner | None = None,
        gates: list[BaseGate] | None = None,
    ) -> None:
        self.runner = runner or DockerSandboxRunner()
        self.gates = gates or [
            BaselineHealthGate(),
            PatchAppliesGate(),
            FailToPassGate(),
            ReferencePassesGate(),
            NoRegressionGate(),
            DeterminismFlakinessGate(),
            IsolationGate(),
        ]

    def validate_context(
        self,
        ctx: TaskContext,
        *,
        task_id: str,
        flakiness_runs: int | None = None,
    ) -> ValidationReport:
        """Run validation gates against an in-memory TaskContext without modifying task_dir files."""
        runs = flakiness_runs if flakiness_runs is not None else ctx.flakiness_runs
        start_ts = time.monotonic()
        outcomes: list[GateOutcome] = []
        failed_gate: str | None = None

        for idx, gate in enumerate(self.gates):
            outcome = gate.run(self.runner, ctx)
            outcomes.append(outcome)
            if not outcome.passed:
                failed_gate = gate.gate_code
                for skipped in self.gates[idx + 1 :]:
                    outcomes.append(
                        GateOutcome(
                            gate_code=skipped.gate_code,
                            gate_type=skipped.gate_type,
                            passed=False,
                            reason=f"Skipped after {failed_gate} failure.",
                        )
                    )
                break

        return ValidationReport(
            task_id=task_id,
            passed=failed_gate is None,
            failed_gate=failed_gate,
            duration_sec=round(time.monotonic() - start_ts, 3),
            flakiness_runs=runs,
            validated_at=datetime.now(timezone.utc).isoformat(),
            gates=outcomes,
        )

    def validate_task_dir(
        self,
        task_dir: Path,
        *,
        flakiness_runs: int = 5,
        sandbox_config: SandboxConfig | None = None,
    ) -> ValidationReport:
        """Load task package from disk, run all gates, and write report + run.sh."""
        task_json_path = task_dir / "task.json"
        task_meta = json.loads(task_json_path.read_text(encoding="utf-8")) if task_json_path.exists() else {}
        task_id = str(task_meta.get("task_id") or task_dir.name)
        repo_base_dir = task_dir / "repo_base"
        langs = task_meta.get("languages") or []
        if langs:
            language = str(langs[0]).lower().strip()
        elif (repo_base_dir / "package.json").is_file():
            language = "typescript" if (repo_base_dir / "tsconfig.json").is_file() else "javascript"
        else:
            language = "python"

        if sandbox_config is None:
            cfg = SandboxConfig(image=sandbox_image_for_language(language))
        else:
            cfg = sandbox_config

        test_command = "npx jest" if is_js_ts_language(language) else "pytest"
        patch_path = task_dir / "reference_solution.patch"
        patch_bytes = patch_path.read_bytes() if patch_path.exists() else b""
        ctx = TaskContext(
            task_dir=task_dir,
            repo_base_dir=repo_base_dir,
            patch_bytes=patch_bytes,
            hidden_tests=_load_hidden_tests(task_dir / "tests"),
            test_command=test_command,
            flakiness_runs=flakiness_runs,
            sandbox_config=cfg,
            language=language,
        )
        report = self.validate_context(ctx, task_id=task_id, flakiness_runs=flakiness_runs)
        outcomes = report.gates

        (task_dir / "validation_report.json").write_text(
            report.model_dump_json(indent=2) + "\n",
            encoding="utf-8",
        )
        (task_dir / "run.sh").write_bytes(
            _build_run_sh(task_id, cfg, flakiness_runs, language=language).encode("utf-8")
        )

        if task_json_path.exists():
            task_meta["gates"] = {g.gate_code: g.passed for g in outcomes}
            task_meta["status"] = "validated" if report.passed else "rejected"
            task_json_path.write_text(json.dumps(task_meta, indent=2) + "\n", encoding="utf-8")

        return report
