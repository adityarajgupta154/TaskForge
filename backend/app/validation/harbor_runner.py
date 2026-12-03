"""Automated Harbor 0.25.x CLI runner, determinism checker, and flaky-test detector."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any, Callable

from pydantic import BaseModel, Field

from app.validation.gates import GateOutcome


class HarborPrerequisiteError(RuntimeError):
    """Raised when Docker or Harbor 0.25.x CLI prerequisites are not available."""


class HarborTrialAttempt(BaseModel):
    """Parsed verifier and exception results from one Harbor trial directory."""

    trial_name: str
    trial_dir: str
    reward: float | None = None
    regression_ok: bool = False
    p2p_count: int = 0
    p2p_failures: list[str] = Field(default_factory=list)
    p2p_outcomes_hash: str = ""
    f2p_passed: int = 0
    f2p_total: int = 0
    f2p_outcomes: dict[str, str] = Field(default_factory=dict)
    f2p_collection_error: bool = False
    exception_type: str = ""
    exception_message: str = ""
    raw_log_excerpt: str = ""


class HarborAgentRunSummary(BaseModel):
    """Aggregated verdict across k repeated Harbor attempts for nop or oracle."""

    agent: str
    command: list[str]
    exit_code: int
    expected_reward: float
    repeats_requested: int
    attempts: list[HarborTrialAttempt] = Field(default_factory=list)
    rewards: list[float | None] = Field(default_factory=list)
    null_reward_count: int = 0
    passed: bool = False
    deterministic: bool = False
    flaky_tests: list[str] = Field(default_factory=list)
    failure_reason: str = ""
    job_dir: str = ""
    cli_stdout: str = ""
    cli_stderr: str = ""


class HarborValidationResult(BaseModel):
    """Combined Harbor validation output (`lint`, `nop`, `oracle`, determinism)."""

    task_id: str
    task_dir: str
    harbor_version: str = ""
    lint_passed: bool = True
    lint_output: str = ""
    nop: HarborAgentRunSummary
    oracle: HarborAgentRunSummary
    flaky: bool = False
    flaky_tests: list[str] = Field(default_factory=list)
    passed: bool = False
    duration_sec: float = 0.0
    raw_logs_dir: str = ""

    def failure_logs(self) -> str:
        """Collect concise failure context across lint/nop/oracle for the repair loop."""
        parts: list[str] = []
        if not self.lint_passed and self.lint_output:
            parts.append(f"[harbor lint]\n{self.lint_output[-1200:]}")
        for summary in (self.nop, self.oracle):
            if not summary.passed or not summary.deterministic:
                parts.append(f"[harbor {summary.agent}] reason={summary.failure_reason}")
                for att in summary.attempts:
                    if att.raw_log_excerpt:
                        parts.append(f"--- {att.trial_name} ---\n{att.raw_log_excerpt[-1200:]}")
        return "\n".join(parts)[:3000]

    def to_gate_outcomes(self) -> list[GateOutcome]:
        """Convert Harbor run outcomes into pipeline GateOutcome entries."""
        gates: list[GateOutcome] = []
        if self.lint_output:
            gates.append(
                GateOutcome(
                    gate_code="HARBOR_LINT",
                    gate_type="hard",
                    passed=self.lint_passed,
                    reason="harbor lint passed." if self.lint_passed else f"harbor lint failed: {self.lint_output[:200]}",
                    logs=self.lint_output[-1500:],
                )
            )
        gates.append(
            GateOutcome(
                gate_code="HARBOR_NOP",
                gate_type="hard",
                passed=self.nop.passed,
                reason="All nop attempts returned reward=0.0 with clean F2P fail and P2P pass."
                if self.nop.passed
                else (self.nop.failure_reason or "Harbor nop validation failed."),
                details={"rewards": self.nop.rewards, "null_rewards": self.nop.null_reward_count},
                logs=self.nop.failure_reason,
            )
        )
        gates.append(
            GateOutcome(
                gate_code="HARBOR_ORACLE",
                gate_type="hard",
                passed=self.oracle.passed,
                reason="All oracle attempts returned reward=1.0 with zero regressions."
                if self.oracle.passed
                else (self.oracle.failure_reason or "Harbor oracle validation failed."),
                details={"rewards": self.oracle.rewards, "null_rewards": self.oracle.null_reward_count},
                logs=self.oracle.failure_reason,
            )
        )
        det_ok = self.nop.deterministic and self.oracle.deterministic and not self.flaky
        gates.append(
            GateOutcome(
                gate_code="HARBOR_DETERMINISM",
                gate_type="hard",
                passed=det_ok,
                reason="Zero flakiness across repeated Harbor nop/oracle attempts."
                if det_ok
                else f"Detected non-determinism / flaky tests across Harbor runs: {self.flaky_tests}",
                details={"flaky": self.flaky, "flaky_tests": self.flaky_tests},
            )
        )
        return gates


def check_docker_running() -> tuple[bool, str]:
    """Return (is_running, diagnostic_message) for host Docker daemon."""
    docker_bin = shutil.which("docker")
    if not docker_bin:
        return False, "Docker CLI (`docker`) is not installed or not in PATH."
    try:
        proc = subprocess.run([docker_bin, "info"], capture_output=True, text=True, timeout=12)
        if proc.returncode == 0:
            return True, "Docker daemon is running."
        return False, f"Docker daemon is not reachable (`docker info` failed): {(proc.stderr or proc.stdout).strip()[:240]}"
    except Exception as exc:
        return False, f"Docker health check failed: {exc}"


def check_harbor_cli() -> tuple[bool, str, str]:
    """Return (available_0_25, version_str, diagnostic_message) for `harbor` CLI."""
    harbor_bin = shutil.which("harbor")
    if not harbor_bin:
        return False, "", (
            "`harbor` CLI is not installed (expected harbor==0.25.x on Python >=3.12). "
            "Install Python 3.12 + `pip install harbor==0.25.0` or run via TaskForge Docker image."
        )
    try:
        proc = subprocess.run([harbor_bin, "--version"], capture_output=True, text=True, timeout=15)
        raw = (proc.stdout or proc.stderr or "").strip()
        m = re.search(r"(\d+\.\d+\.\d+)", raw)
        ver = m.group(1) if m else raw
        if proc.returncode == 0 and ver.startswith("0.25."):
            return True, ver, f"harbor {ver}"
        return False, ver, (
            f"Found harbor CLI `{raw or 'unknown'}` (exit={proc.returncode}), expected `0.25.x`. "
            "Install `pip install harbor==0.25.0`."
        )
    except Exception as exc:
        return False, "", f"Failed running `harbor --version`: {exc}"


def assert_harbor_prerequisites() -> str:
    """Ensure Docker daemon and `harbor 0.25.x` CLI are ready; raise clear fix message if not."""
    docker_ok, docker_msg = check_docker_running()
    harbor_ok, harbor_ver, harbor_msg = check_harbor_cli()
    if not docker_ok or not harbor_ok:
        raise HarborPrerequisiteError(f"Docker check: {docker_msg} | Harbor check: {harbor_msg}")
    return harbor_ver


def build_harbor_run_command(
    task_dir: Path,
    *,
    agent: str,
    repeats: int,
    jobs_dir: Path,
    job_name: str,
) -> list[str]:
    """Build exact Harbor 0.25.x `harbor run` CLI command."""
    return [
        "harbor",
        "run",
        "-p",
        str(task_dir),
        "-a",
        agent,
        "-k",
        str(repeats),
        "-o",
        str(jobs_dir),
        "--job-name",
        job_name,
        "--no-delete",
        "-y",
    ]


def _extract_reward_from_trial_dir(trial_dir: Path) -> float | None:
    """Read numeric reward from verifier/reward.txt or reward.json or result.json; return None on crash."""
    txt_path = trial_dir / "verifier" / "reward.txt"
    if txt_path.is_file():
        raw = txt_path.read_text(encoding="utf-8", errors="replace").strip()
        if raw:
            try:
                return float(raw.splitlines()[0].strip())
            except ValueError:
                return None

    json_path = trial_dir / "verifier" / "reward.json"
    if json_path.is_file():
        try:
            payload = json.loads(json_path.read_text(encoding="utf-8"))
            if isinstance(payload, dict) and payload:
                val = next(iter(payload.values()))
                return float(val) if val is not None else None
        except Exception:
            return None

    result_path = trial_dir / "result.json"
    if result_path.is_file():
        try:
            data = json.loads(result_path.read_text(encoding="utf-8"))
            rewards = (data.get("verifier_result") or {}).get("rewards")
            if isinstance(rewards, dict) and rewards:
                val = next(iter(rewards.values()))
                return float(val) if val is not None else None
        except Exception:
            return None
    return None


def _read_trial_attempt(trial_dir: Path) -> HarborTrialAttempt:
    reward = _extract_reward_from_trial_dir(trial_dir)
    details: dict[str, Any] = {}
    details_path = trial_dir / "verifier" / "details.json"
    if details_path.is_file():
        try:
            details = json.loads(details_path.read_text(encoding="utf-8"))
        except Exception:
            details = {}

    exc_type = ""
    exc_msg = ""
    result_path = trial_dir / "result.json"
    if result_path.is_file():
        try:
            res_json = json.loads(result_path.read_text(encoding="utf-8"))
            exc_info = res_json.get("exception_info") or {}
            exc_type = str(exc_info.get("exception_type") or "")
            exc_msg = str(exc_info.get("exception_message") or "")
        except Exception:
            pass
    exc_txt = trial_dir / "exception.txt"
    if not exc_msg and exc_txt.is_file():
        exc_msg = exc_txt.read_text(encoding="utf-8", errors="replace")[:500]

    excerpts: list[str] = []
    for fname in ("exception.txt", "verifier/feature.log", "verifier/regression.log"):
        fpath = trial_dir / fname
        if fpath.is_file():
            content = fpath.read_text(encoding="utf-8", errors="replace").strip()
            if content:
                excerpts.append(f"[{fname}]\n{content[-800:]}")

    return HarborTrialAttempt(
        trial_name=trial_dir.name,
        trial_dir=str(trial_dir),
        reward=reward,
        regression_ok=bool(details.get("regression_ok", reward is not None and reward > 0.0)),
        p2p_count=int(details.get("p2p_count", 0)),
        p2p_failures=[str(x) for x in details.get("p2p_failures", [])],
        p2p_outcomes_hash=str(details.get("p2p_outcomes_hash", "")),
        f2p_passed=int(details.get("f2p_passed", 0)),
        f2p_total=int(details.get("f2p_total", 0)),
        f2p_outcomes={str(k): str(v) for k, v in (details.get("f2p_outcomes") or {}).items()},
        f2p_collection_error=bool(details.get("f2p_collection_error", False)),
        exception_type=exc_type,
        exception_message=exc_msg,
        raw_log_excerpt="\n".join(excerpts)[:1800],
    )


def _detect_flakiness(attempts: list[HarborTrialAttempt]) -> list[str]:
    """Compare reward and per-test outcomes across attempts to isolate flaky tests."""
    flaky: list[str] = []
    rewards = [a.reward for a in attempts]
    if len(set(rewards)) > 1:
        flaky.append(f"reward_drift:{rewards}")

    if any(a.f2p_outcomes for a in attempts):
        all_keys = sorted({k for a in attempts for k in a.f2p_outcomes})
        for key in all_keys:
            statuses = {a.f2p_outcomes.get(key, "<missing>") for a in attempts}
            if len(statuses) > 1:
                flaky.append(key)

    p2p_hashes = {a.p2p_outcomes_hash for a in attempts if a.p2p_outcomes_hash}
    if len(p2p_hashes) > 1:
        p2p_fail_sets = {tuple(sorted(a.p2p_failures)) for a in attempts}
        if len(p2p_fail_sets) > 1:
            flipped = {t for s in p2p_fail_sets for t in s}
            flaky.extend(sorted(f"p2p:{t}" for t in flipped) or ["p2p_outcomes_drift"])
        else:
            flaky.append("p2p_outcomes_drift")

    return sorted(set(flaky))


def parse_harbor_job_dir(
    job_dir: Path,
    *,
    agent: str,
    command: list[str],
    exit_code: int,
    expected_reward: float,
    repeats: int,
    cli_stdout: str = "",
    cli_stderr: str = "",
) -> HarborAgentRunSummary:
    """Parse Harbor job directory outputs, detect null rewards/crashes, and prove determinism."""
    trial_dirs = sorted(
        d
        for d in (job_dir.iterdir() if job_dir.is_dir() else [])
        if d.is_dir() and ((d / "verifier").is_dir() or (d / "result.json").is_file() or (d / "exception.txt").is_file())
    )
    attempts = [_read_trial_attempt(td) for td in trial_dirs]
    rewards = [a.reward for a in attempts]
    null_count = sum(1 for r in rewards if r is None)
    flaky_tests = _detect_flakiness(attempts) if len(attempts) >= 2 else []
    deterministic = (len(attempts) == repeats) and (null_count == 0) and (len(flaky_tests) == 0)

    failure_reasons: list[str] = []
    if len(attempts) < repeats:
        failure_reasons.append(f"Expected {repeats} Harbor trial attempt(s), found {len(attempts)} in {job_dir}.")
    if null_count > 0:
        crashes = "; ".join(
            f"{a.trial_name}: {a.exception_type or 'NullReward'} {a.exception_message[:120]}"
            for a in attempts
            if a.reward is None
        )
        failure_reasons.append(f"Harbor environment crash / null reward ({null_count}/{len(attempts)}): {crashes}")

    for att in attempts:
        if att.reward is None:
            continue
        if abs(att.reward - expected_reward) > 1e-6:
            failure_reasons.append(f"{att.trial_name}: reward={att.reward} != expected {expected_reward}")
        if not att.regression_ok:
            failure_reasons.append(f"{att.trial_name}: baseline P2P regressions detected ({att.p2p_failures[:5]})")
        if expected_reward == 0.0:
            if att.f2p_collection_error:
                failure_reasons.append(f"{att.trial_name}: F2P tests hit import/collection error instead of assertion failure")
            if att.f2p_passed > 0 and att.f2p_total > 0 and att.f2p_passed == att.f2p_total:
                failure_reasons.append(f"{att.trial_name}: F2P tests unexpectedly passed on unpatched base")
        if expected_reward == 1.0 and att.f2p_total > 0 and att.f2p_passed < att.f2p_total:
            failure_reasons.append(f"{att.trial_name}: only {att.f2p_passed}/{att.f2p_total} F2P tests passed on oracle")

    if flaky_tests:
        failure_reasons.append(f"Non-deterministic / flaky results across {repeats} runs: {flaky_tests}")

    passed = (len(failure_reasons) == 0) and (len(attempts) == repeats) and (null_count == 0) and deterministic
    return HarborAgentRunSummary(
        agent=agent,
        command=command,
        exit_code=exit_code,
        expected_reward=expected_reward,
        repeats_requested=repeats,
        attempts=attempts,
        rewards=rewards,
        null_reward_count=null_count,
        passed=passed,
        deterministic=deterministic,
        flaky_tests=flaky_tests,
        failure_reason=" | ".join(failure_reasons),
        job_dir=str(job_dir),
        cli_stdout=cli_stdout[-2500:],
        cli_stderr=cli_stderr[-2500:],
    )


def validate_harbor_task(
    task_dir: Path,
    *,
    repeats: int = 3,
    logs_root: Path | None = None,
    check_lint: bool = True,
    harbor_version: str = "",
    command_runner: Callable[..., subprocess.CompletedProcess[str]] | None = None,
) -> HarborValidationResult:
    """Run Harbor `lint`, `nop` (k=repeats), and `oracle` (k=repeats) against a task directory."""
    t0 = time.monotonic()
    resolved_dir = Path(task_dir).resolve()
    task_id = resolved_dir.name
    run_cmd = command_runner or (
        lambda cmd: subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=900)
    )

    jobs_root = (Path(logs_root) if logs_root else (resolved_dir.parent / "_harbor_logs" / task_id)).resolve()
    jobs_root.mkdir(parents=True, exist_ok=True)

    lint_passed = True
    lint_output = ""
    if check_lint:
        lint_proc = run_cmd(["harbor", "lint", str(resolved_dir)])
        lint_output = f"{lint_proc.stdout}\n{lint_proc.stderr}".strip()
        lint_passed = lint_proc.returncode == 0
        (jobs_root / "lint.log").write_text(lint_output + "\n", encoding="utf-8")

    summaries: dict[str, HarborAgentRunSummary] = {}
    for agent, expected_reward in (("nop", 0.0), ("oracle", 1.0)):
        job_name = agent
        job_dir = jobs_root / job_name
        if job_dir.exists():
            shutil.rmtree(job_dir, ignore_errors=True)
        cmd = build_harbor_run_command(
            resolved_dir,
            agent=agent,
            repeats=repeats,
            jobs_dir=jobs_root,
            job_name=job_name,
        )
        proc = run_cmd(cmd)
        (jobs_root / f"{agent}_cli.log").write_text(
            f"$ {' '.join(cmd)}\nexit={proc.returncode}\n--- stdout ---\n{proc.stdout}\n--- stderr ---\n{proc.stderr}\n",
            encoding="utf-8",
        )
        summaries[agent] = parse_harbor_job_dir(
            job_dir,
            agent=agent,
            command=cmd,
            exit_code=proc.returncode,
            expected_reward=expected_reward,
            repeats=repeats,
            cli_stdout=proc.stdout,
            cli_stderr=proc.stderr,
        )

    nop_sum = summaries["nop"]
    oracle_sum = summaries["oracle"]
    all_flaky = sorted(set(nop_sum.flaky_tests + oracle_sum.flaky_tests))
    flaky = len(all_flaky) > 0
    overall_passed = lint_passed and nop_sum.passed and oracle_sum.passed and not flaky

    return HarborValidationResult(
        task_id=task_id,
        task_dir=str(resolved_dir),
        harbor_version=harbor_version,
        lint_passed=lint_passed,
        lint_output=lint_output,
        nop=nop_sum,
        oracle=oracle_sum,
        flaky=flaky,
        flaky_tests=all_flaky,
        passed=overall_passed,
        duration_sec=round(time.monotonic() - t0, 2),
        raw_logs_dir=str(jobs_root),
    )
