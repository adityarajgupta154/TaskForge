"""CLI entrypoint: python -m app.validation <task_dir>."""

import argparse
import sys
from pathlib import Path

from app.sandbox.base import SandboxConfig, SandboxError
from app.sandbox.docker_runner import DockerSandboxRunner
from app.validation.validator import Validator


def main(argv: list[str] | None = None) -> int:
    """Validate a task directory inside the Docker sandbox and print results."""
    parser = argparse.ArgumentParser(description="Validate a TaskForge task package.")
    parser.add_argument("task_dir", type=Path, help="Path to tasks/<task_id>")
    parser.add_argument("--flakiness-runs", type=int, default=5, help="Number of H5 repeatability runs")
    parser.add_argument("--image", default="taskforge-sandbox-py:3.11", help="Docker sandbox image")
    parser.add_argument("--timeout", type=int, default=60, help="Per-command timeout in seconds")
    args = parser.parse_args(argv)

    task_dir = args.task_dir.resolve()
    if not task_dir.exists():
        print(f"Task directory not found: {task_dir}", file=sys.stderr)
        return 2

    runner = DockerSandboxRunner()
    dockerfile = Path(__file__).resolve().parents[3] / "sandbox" / "python.Dockerfile"
    try:
        runner.ensure_image(args.image, dockerfile_path=dockerfile)
        cfg = SandboxConfig(image=args.image, timeout_sec=args.timeout)
        report = Validator(runner=runner).validate_task_dir(
            task_dir,
            flakiness_runs=args.flakiness_runs,
            sandbox_config=cfg,
        )
    except SandboxError as exc:
        print(f"Sandbox error: {exc}", file=sys.stderr)
        return 2

    for gate in report.gates:
        mark = "PASS" if gate.passed else "FAIL"
        print(f"[{mark}] {gate.gate_code}: {gate.reason}")
    print(f"Verdict: {'VALIDATED' if report.passed else 'REJECTED'} ({report.duration_sec}s)")
    return 0 if report.passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
